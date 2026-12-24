import base64
import io
import random
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from PIL import Image

from harness import db, secrets
from harness.core.guardrails import Guardrails
from harness.core.registry import load
from harness.imaging import processor
from harness.providers import router as r
from harness.providers.cloudflare import CloudflareAdapter
from harness.providers.template_bg import TemplateBackground

SNAP = {"data_policy": "hosted_images",
        "render_pack": {"gradient": ["#323075", "#CC1579"], "colors": {"primary": "#2B3175", "secondary": "#CC1579"}},
        "qc_rules": {"brand_names": ["Sonargaon University"]}, "image_style_pack": {"style_words": "bright daylight"}}


def noisy_jpeg(size=1024):
    rnd = random.Random(1)
    img = Image.new("RGB", (size, size))
    img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(size * size)])
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return buf.getvalue()


NOISY = noisy_jpeg(512)


def flat_jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), (40, 40, 40)).save(buf, "JPEG")
    return buf.getvalue()


class Counter:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, request):
        self.calls += 1
        resp = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return resp(request) if callable(resp) else resp


def ok_image(img_bytes=None):
    return httpx.Response(200, json={"success": True, "result": {"image": base64.b64encode(img_bytes or NOISY).decode()}})


def make_router(conn, handler, snapshot=SNAP):
    secrets.set("cloudflare_api_token", "test-token-1234567890")
    secrets.set("cloudflare_account_id", "a" * 32)
    cf = CloudflareAdapter(client=httpx.Client(transport=httpx.MockTransport(handler)))
    spec = load(conn).get("image.background")
    return r.Router(conn, spec, Guardrails(conn, snapshot),
                    adapters={"cloudflare_flux_schnell": cf, "template_background": TemplateBackground()},
                    snapshot=snapshot)


def req(**kw):
    base = dict(prompt="students on a sunny campus, no text", negative_prompt="text", width=1080, height=1350,
                seed=7, out_dir=None)
    base.update(kw)
    return r.BackgroundRequest(**base)


@pytest.fixture
def out(isolated):
    return isolated / "jobs" / "j1" / "tasks" / "t1"


def test_cloudflare_success_logged(conn, out):
    h = Counter(ok_image())
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert asset.provider == "cloudflare_flux_schnell" and asset.fallback_note is None
    row = conn.execute("SELECT provider, outcome, units_used, model_version FROM provider_call").fetchone()
    assert (row["provider"], row["outcome"], row["units_used"]) == ("cloudflare_flux_schnell", "ok", 57.6)
    assert row["model_version"] == "@cf/black-forest-labs/flux-1-schnell"


def test_request_body_has_prompt_and_steps_only(conn, out):
    import json
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        assert request.headers["authorization"] == "Bearer test-token-1234567890"
        assert "/accounts/" + "a" * 32 + "/ai/run/@cf/black-forest-labs/flux-1-schnell" in str(request.url)
        return ok_image()

    make_router(conn, handler).generate(req(out_dir=out), task_id="t1")
    assert seen == {"prompt": "students on a sunny campus, no text", "steps": 4}


def test_quota_429_moves_on_at_once(conn, out):
    h = Counter(httpx.Response(429, json={"errors": [{"message": "daily free allocation used"}]}))
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert h.calls == 1 and asset.provider == "template_background"
    assert "quota" in asset.fallback_note.lower()


def test_5xx_retries_once_then_next(conn, out):
    h = Counter(httpx.Response(502, text="bad gateway"))
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert h.calls == 2 and asset.provider == "template_background"


def test_401_is_config_error_no_retry(conn, out):
    h = Counter(httpx.Response(401, json={"errors": [{"message": "Authentication error"}]}))
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert h.calls == 1 and "token rejected" in asset.fallback_note.lower()
    assert conn.execute("SELECT outcome FROM provider_call").fetchone()[0] == "config_error"


def test_breaker_opens_after_three_failures(conn, out):
    for _ in range(3):
        conn.execute("INSERT INTO provider_call(id, provider, outcome, at) VALUES (?,?,?,?)",
                     (db.new_id(), "cloudflare_flux_schnell", "error", db.now()))
    h = Counter(ok_image())
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert h.calls == 0 and asset.provider == "template_background" and "paused" in asset.fallback_note


def test_breaker_closes_after_ten_minutes(conn, out):
    old = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
    for _ in range(3):
        conn.execute("INSERT INTO provider_call(id, provider, outcome, at) VALUES (?,?,?,?)",
                     (db.new_id(), "cloudflare_flux_schnell", "error", old))
    h = Counter(ok_image())
    assert make_router(conn, h).generate(req(out_dir=out), task_id="t1").provider == "cloudflare_flux_schnell"


def test_local_only_goes_to_template(conn, out):
    h = Counter(ok_image())
    asset = make_router(conn, h, {**SNAP, "data_policy": "local_only"}).generate(req(out_dir=out), task_id="t1")
    assert h.calls == 0 and asset.provider == "template_background"


def test_cache_hit_costs_nothing(conn, out):
    h = Counter(ok_image())
    router = make_router(conn, h)
    router.generate(req(out_dir=out), task_id="t1")
    again = router.generate(req(out_dir=out), task_id="t2")
    assert h.calls == 1 and again.cached is True
    last = conn.execute("SELECT outcome, units_used FROM provider_call ORDER BY at DESC, rowid DESC").fetchone()
    assert (last["outcome"], last["units_used"]) == ("cache_hit", 0)


def test_new_seed_is_a_new_call(conn, out):
    h = Counter(ok_image())
    router = make_router(conn, h)
    router.generate(req(out_dir=out), task_id="t1")
    router.generate(req(out_dir=out, seed=8), task_id="t2")
    assert h.calls == 2


def test_usage_guard_skips_at_90_percent(conn, out):
    conn.execute("INSERT INTO provider_call(id, provider, outcome, units_used, at) VALUES (?,?,?,?,?)",
                 (db.new_id(), "cloudflare_flux_schnell", "ok", 9000, db.now()))
    h = Counter(ok_image())
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert h.calls == 0 and "quota" in asset.fallback_note.lower()


def test_blank_image_from_provider_is_a_failure(conn, out):
    h = Counter(ok_image(flat_jpeg()))
    asset = make_router(conn, h).generate(req(out_dir=out), task_id="t1")
    assert asset.provider == "template_background" and "blank" in asset.fallback_note.lower()


def test_missing_token_skips_cloudflare(conn, out):
    h = Counter(ok_image())
    router = make_router(conn, h)
    secrets.set("cloudflare_api_token", "")
    asset = router.generate(req(out_dir=out), task_id="t1")
    assert h.calls == 0 and "not configured" in asset.fallback_note


def test_template_background_is_brand_gradient(out):
    path = TemplateBackground().generate_to(req(out_dir=out), SNAP["render_pack"], out / "bg.png")
    info = processor.verify(path)
    assert (info.width, info.height) == (1080, 1350)


def test_blank_image_rejected_by_verify(out):
    p = out / "flat.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 800), (10, 10, 10)).save(p)
    with pytest.raises(processor.ImageRejected, match="blank"):
        processor.verify(p)
