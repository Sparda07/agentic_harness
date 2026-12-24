"""Model Gateway: every model call goes through here.

Maps a role to a model, pins the digest, applies per-role settings, measures
tokens and time, checks health and unloads models.

A role may name a hosted twin (models.yaml `hosted:`). The twin is tried first when the caller allows hosted
text (the brand's data policy is hosted_all), Cloudflare is set up, and the shared daily allocation is below the
quota guard; any failure there falls back to the local model, so the harness keeps working offline.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from harness import db, secrets, settings
from harness.core.context import BuiltPrompt
from harness.errors import HarnessError, ModelUnavailable, PermanentError, TransientError


@dataclass
class Health:
    ok: bool
    reason: str = ""
    fix_command: str = ""
    digest: str = ""


@dataclass
class GatewayResult:
    content: str
    model: str
    digest: str
    tokens_in: int
    tokens_out: int
    prompt_ms: int
    gen_ms: int


def load_roles() -> dict:
    return settings.load_yaml("models.yaml").get("roles", {})


class ModelGateway:
    def __init__(self, conn, client: httpx.Client | None = None, base_url: str | None = None, cloud=None):
        self.conn = conn
        self.roles = load_roles()
        self.client = client or httpx.Client(base_url=base_url or settings.OLLAMA_URL, timeout=httpx.Timeout(10.0))
        if cloud is None:
            from harness.providers.cloudflare import CloudflareText
            cloud = CloudflareText()
        self.cloud = cloud

    def hosted_role(self, role: str) -> str | None:
        name = self.role(role).get("hosted")
        return name if name and name in self.roles else None

    def hosted_ready(self, role: str) -> Health:
        """Can the hosted twin of this role be used right now? (set up and under the shared quota guard)"""
        name = self.hosted_role(role)
        if not name:
            return Health(False, "no hosted model configured")
        if not self.cloud.configured():
            return Health(False, "Cloudflare token or account id is not stored", "python -m scripts.import_secrets")
        from harness.providers.cloudflare import NAME as IMAGE_PROVIDER
        from harness.providers.router import quota_exhausted, usage_today
        alloc = (settings.load_yaml("providers.yaml").get(IMAGE_PROVIDER, {}).get("allocation") or {})
        share = settings.load_yaml("guardrails.yaml").get("quota_guard_share", 0.9)
        if alloc.get("units") and usage_today(self.conn, IMAGE_PROVIDER) >= share * float(alloc["units"]):
            return Health(False, "the shared daily Cloudflare allocation is almost used")
        if quota_exhausted(self.conn, self.roles[name].get("provider", "cloudflare_llm")):
            return Health(False, "Cloudflare reported the daily allocation as used")
        return Health(True, digest=self.roles[name]["model"])

    def role(self, name: str) -> dict:
        if name not in self.roles:
            raise PermanentError(f"no model configured for role '{name}' in config/models.yaml")
        return self.roles[name]

    def health(self, role: str) -> Health:
        cfg = self.role(role)
        model = cfg["model"]
        try:
            r = self.client.get("/api/tags", timeout=5)
            r.raise_for_status()
        except (httpx.HTTPError, OSError):
            return Health(False, "Ollama is not running", "Start Ollama (run: ollama serve)")
        for m in r.json().get("models", []):
            if m.get("name") == model or m.get("model") == model:
                return Health(True, digest=m.get("digest", ""))
        return Health(False, f"Model {model} is not installed", f"ollama pull {model}")

    def chat(self, role: str, built: BuiltPrompt, schema: dict, task_id: str | None = None,
             prompt_ref: str | None = None, allow_hosted: bool = False) -> GatewayResult:
        if allow_hosted and self.hosted_ready(role).ok:
            try:
                return self._chat_hosted(self.hosted_role(role), built, task_id, prompt_ref)
            except HarnessError:
                pass  # logged in _chat_hosted; the local model takes over
        return self._chat_local(role, built, schema, task_id, prompt_ref)

    def _chat_hosted(self, name: str, built: BuiltPrompt, task_id, prompt_ref) -> GatewayResult:
        cfg = self.roles[name]
        provider = cfg.get("provider", "cloudflare_llm")
        started = time.monotonic()
        try:
            answer = self.cloud.chat(cfg, built.messages)
        except HarnessError as exc:
            self._log(task_id, cfg["model"], built, prompt_ref, "quota" if exc.kind == "quota" else "error", started,
                      detail=secrets.redact(str(exc)), provider=provider)
            raise
        ms = int((time.monotonic() - started) * 1000)
        result = GatewayResult(content=answer.content, model=cfg["model"], digest="hosted", tokens_in=answer.tokens_in,
                               tokens_out=answer.tokens_out, prompt_ms=0, gen_ms=ms)
        self._log(task_id, cfg["model"], built, prompt_ref, "ok", started, result, provider=provider, units=answer.neurons)
        return result

    def _chat_local(self, role: str, built: BuiltPrompt, schema: dict, task_id, prompt_ref) -> GatewayResult:
        cfg = self.role(role)
        health = self.health(role)
        if not health.ok:
            raise ModelUnavailable(health.reason, health.fix_command)
        body = {
            "model": cfg["model"], "messages": built.messages, "stream": False, "format": schema,
            "think": bool(cfg.get("think", False)), "options": cfg.get("options", {}),
        }
        if cfg.get("keep_alive"):
            body["keep_alive"] = cfg["keep_alive"]
        version = f"{cfg['model']}@{health.digest[:12]}"
        started = time.monotonic()
        try:
            r = self.client.post("/api/chat", json=body, timeout=cfg.get("timeout_s", 900))
        except httpx.TimeoutException as exc:
            self._log(task_id, version, built, prompt_ref, "timeout", started, detail=str(exc))
            raise TransientError(f"model timed out after {cfg.get('timeout_s', 900)} s") from exc
        except (httpx.HTTPError, OSError) as exc:
            self._log(task_id, version, built, prompt_ref, "error", started, detail=str(exc))
            raise ModelUnavailable("Ollama is not running", "Start Ollama (run: ollama serve)") from exc
        if r.status_code == 404:
            self._log(task_id, version, built, prompt_ref, "error", started, detail=r.text[:300])
            raise ModelUnavailable(f"Model {cfg['model']} is not installed", f"ollama pull {cfg['model']}")
        if r.status_code >= 500:
            self._log(task_id, version, built, prompt_ref, "error", started, detail=r.text[:300])
            raise TransientError(f"Ollama error {r.status_code}")
        if r.status_code >= 400:
            self._log(task_id, version, built, prompt_ref, "error", started, detail=r.text[:300])
            raise PermanentError(f"Ollama refused the request ({r.status_code}): {r.text[:200]}")
        data = r.json()
        result = GatewayResult(
            content=data.get("message", {}).get("content", ""), model=cfg["model"], digest=health.digest,
            tokens_in=int(data.get("prompt_eval_count", 0)), tokens_out=int(data.get("eval_count", 0)),
            prompt_ms=int(data.get("prompt_eval_duration", 0) / 1e6), gen_ms=int(data.get("eval_duration", 0) / 1e6),
        )
        self._log(task_id, version, built, prompt_ref, "ok", started, result)
        return result

    def unload(self, role: str) -> None:
        cfg = self.role(role)
        try:
            self.client.post("/api/generate", json={"model": cfg["model"], "keep_alive": 0}, timeout=10)
        except httpx.HTTPError:
            pass

    def _log(self, task_id, version, built: BuiltPrompt, prompt_ref, outcome, started, result: GatewayResult | None = None,
             detail: str = "", provider: str = "ollama", units: float = 0.0) -> None:
        self.conn.execute(
            "INSERT INTO provider_call(id, task_id, provider, model_version, prompt_version, tokens_in, tokens_out,"
            " prompt_ref, outcome, latency_ms, units_used, detail, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (db.new_id("pc_"), task_id, provider, version, built.template_version,
             result.tokens_in if result else built.tokens, result.tokens_out if result else 0, prompt_ref, outcome,
             int((time.monotonic() - started) * 1000), units, detail[:500], db.now()),
        )
