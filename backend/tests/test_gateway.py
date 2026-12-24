import json

import httpx
import pytest

from harness.core.context import BuiltPrompt
from harness.core.gateway import ModelGateway
from harness.errors import ModelUnavailable, TransientError

TAGS = {"models": [{"name": "qwen3:4b", "model": "qwen3:4b", "digest": "abc123def4567890"}]}
CHAT = {"model": "qwen3:4b", "message": {"role": "assistant", "content": '{"ok": true}'},
        "prompt_eval_count": 812, "eval_count": 145, "prompt_eval_duration": 41_000_000_000,
        "eval_duration": 19_000_000_000, "done": True}


def built():
    return BuiltPrompt(messages=[{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
                       tokens=10, trimmed=[], template_version="planner_details_v1", sha256="f" * 64,
                       counts={})


def gateway(conn, handler):
    return ModelGateway(conn, client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://ollama"))


def test_gateway_sends_role_settings(conn):
    seen = {}

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=TAGS)
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=CHAT)

    gateway(conn, handler).chat("planner", built(), schema={"type": "object"}, task_id="t1")
    assert seen["model"] == "qwen3:4b" and seen["stream"] is False and seen["think"] is False
    assert seen["format"] == {"type": "object"}
    assert seen["options"] == {"temperature": 0.4, "num_ctx": 8192, "num_predict": 1200}


def test_gateway_records_digest_and_tokens(conn):
    def handler(request):
        return httpx.Response(200, json=TAGS if request.url.path == "/api/tags" else CHAT)

    result = gateway(conn, handler).chat("planner", built(), schema={}, task_id="t1", prompt_ref="jobs/j1/p.json")
    assert result.content == '{"ok": true}' and result.digest.startswith("abc123")
    assert (result.tokens_in, result.tokens_out) == (812, 145)
    assert result.prompt_ms == 41000 and result.gen_ms == 19000
    row = conn.execute("SELECT * FROM provider_call").fetchone()
    assert row["provider"] == "ollama" and row["model_version"] == "qwen3:4b@abc123def456"
    assert row["prompt_version"] == "planner_details_v1" and row["tokens_in"] == 812
    assert row["prompt_ref"] == "jobs/j1/p.json" and row["outcome"] == "ok"


def test_model_missing_gives_pull_command(conn):
    def handler(request):
        return httpx.Response(200, json={"models": [{"name": "llama3.2:3b", "digest": "x"}]})

    gw = gateway(conn, handler)
    health = gw.health("planner")
    assert health.ok is False and health.fix_command == "ollama pull qwen3:4b"
    with pytest.raises(ModelUnavailable) as err:
        gw.chat("planner", built(), schema={}, task_id="t1")
    assert err.value.fix_command == "ollama pull qwen3:4b"


def test_ollama_down_is_unavailable(conn):
    def handler(request):
        raise httpx.ConnectError("refused")

    gw = gateway(conn, handler)
    assert gw.health("planner").ok is False
    with pytest.raises(ModelUnavailable, match="not running"):
        gw.chat("planner", built(), schema={}, task_id="t1")


def test_server_error_is_transient_and_logged(conn):
    def handler(request):
        return httpx.Response(200, json=TAGS) if request.url.path == "/api/tags" else httpx.Response(500, text="boom")

    with pytest.raises(TransientError):
        gateway(conn, handler).chat("planner", built(), schema={}, task_id="t1")
    assert conn.execute("SELECT outcome FROM provider_call").fetchone()[0] == "error"


def test_unload_sends_keep_alive_zero(conn):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={})

    gateway(conn, handler).unload("planner")
    assert seen == {"model": "qwen3:4b", "keep_alive": 0}


# --- hosted planner (Cloudflare Workers AI) with local fallback -------------------------------------------------

from harness import db, secrets  # noqa: E402
from harness.providers.cloudflare import CloudflareText  # noqa: E402
from harness.providers.router import usage_today  # noqa: E402

CF_CHAT = {"success": True, "result": {"choices": [{"message": {"role": "assistant", "content": '```json\n{"ok": true}\n```'}}],
                                        "usage": {"prompt_tokens": 140, "completion_tokens": 100, "neurons": 4.2}}}


def hosted_gateway(conn, cloud_handler, ollama_handler=None):
    secrets.set("cloudflare_api_token", "test-token-1234567890")
    secrets.set("cloudflare_account_id", "a" * 32)
    cloud = CloudflareText(client=httpx.Client(transport=httpx.MockTransport(cloud_handler)))

    def no_ollama(request):
        raise AssertionError("Ollama must not be called")

    return ModelGateway(conn, client=httpx.Client(transport=httpx.MockTransport(ollama_handler or no_ollama),
                                                  base_url="http://ollama"), cloud=cloud)


def test_hosted_planner_used_when_the_brand_allows_it(conn):
    seen = {}

    def cloud(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(200, json=CF_CHAT)

    result = hosted_gateway(conn, cloud).chat("planner", built(), schema={"type": "object"}, task_id="t1",
                                              allow_hosted=True)
    assert seen["url"].endswith("/accounts/" + "a" * 32 + "/ai/run/@cf/google/gemma-4-26b-a4b-it")
    assert seen["auth"] == "Bearer test-token-1234567890"
    assert seen["body"]["messages"] == built().messages
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert result.content == '{"ok": true}' and result.tokens_in == 140 and result.tokens_out == 100
    row = conn.execute("SELECT provider, outcome, units_used, tokens_out FROM provider_call").fetchone()
    assert dict(row) == {"provider": "cloudflare_llm", "outcome": "ok", "units_used": 4.2, "tokens_out": 100}


def test_hosted_planner_error_falls_back_to_the_local_model(conn):
    def ollama(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=TAGS)
        return httpx.Response(200, json=CHAT)

    result = hosted_gateway(conn, lambda r: httpx.Response(503, text="busy"), ollama).chat(
        "planner", built(), schema={"type": "object"}, task_id="t1", allow_hosted=True)
    assert result.model == "qwen3:4b" and result.content == '{"ok": true}'
    rows = [tuple(r) for r in conn.execute("SELECT provider, outcome FROM provider_call ORDER BY rowid")]
    assert rows == [("cloudflare_llm", "error"), ("ollama", "ok")]


def test_planner_stays_local_when_the_brand_does_not_allow_hosting(conn):
    def ollama(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=TAGS)
        return httpx.Response(200, json=CHAT)

    def cloud(request):
        raise AssertionError("Cloudflare must not be called")

    result = hosted_gateway(conn, cloud, ollama).chat("planner", built(), schema={"type": "object"}, allow_hosted=False)
    assert result.model == "qwen3:4b"


def test_hosted_planner_skipped_near_the_shared_daily_allocation(conn):
    conn.execute("INSERT INTO provider_call(id, provider, outcome, units_used, at) VALUES ('p1', 'cloudflare_flux_schnell',"
                 " 'ok', 9000, ?)", (db.now(),))

    def ollama(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=TAGS)
        return httpx.Response(200, json=CHAT)

    def cloud(request):
        raise AssertionError("Cloudflare must not be called above 90% of the allocation")

    result = hosted_gateway(conn, cloud, ollama).chat("planner", built(), schema={"type": "object"}, allow_hosted=True)
    assert result.model == "qwen3:4b"


def test_text_and_speech_count_against_the_image_allocation(conn):
    for i, (provider, units) in enumerate([("cloudflare_flux_schnell", 57.6), ("cloudflare_llm", 4.0),
                                           ("cloudflare_speech", 8.0), ("hf_inference", 99.0)]):
        conn.execute("INSERT INTO provider_call(id, provider, outcome, units_used, at) VALUES (?,?,?,?,?)",
                     (f"p{i}", provider, "ok", units, db.now()))
    assert usage_today(conn, "cloudflare_flux_schnell") == pytest.approx(69.6)
