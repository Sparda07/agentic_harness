"""Cloudflare Workers AI adapters: FLUX.1 [schnell] pictures, a hosted text model, and Whisper speech-to-text.

All three share one daily allocation of the account (see providers.yaml, cloudflare_flux_schnell.allocation).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from harness import secrets, settings
from harness.errors import PermanentError, ProviderConfigError, QuotaError, RefusalError, TransientError

NAME = "cloudflare_flux_schnell"
TEXT = "cloudflare_llm"
SPEECH = "cloudflare_speech"
API = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"


def configured() -> bool:
    return bool(secrets.get("cloudflare_api_token")) and bool(secrets.get("cloudflare_account_id"))


def _post(client: httpx.Client, model: str, body: dict, timeout: float) -> dict:
    """One Workers AI call. Maps HTTP failures to the harness error kinds; never puts the token in a message."""
    account = secrets.get("cloudflare_account_id")
    token = secrets.get("cloudflare_api_token")
    if not (account and token):
        raise ProviderConfigError("Cloudflare token or account id is not stored")
    try:
        r = client.post(API.format(account=account, model=model), json=body,
                        headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise TransientError(f"timeout after {timeout:.0f} s") from exc
    except httpx.HTTPError as exc:
        raise TransientError(f"network error: {type(exc).__name__}") from exc
    text = secrets.redact(r.text[:400])
    lowered = text.lower()
    if r.status_code == 429 or (r.status_code >= 400 and ("allocation" in lowered or "neurons" in lowered)):
        raise QuotaError(f"quota or rate limit ({r.status_code})")
    if r.status_code in (401, 403):
        raise ProviderConfigError(f"token rejected ({r.status_code})")
    if r.status_code >= 500:
        raise TransientError(f"server error {r.status_code}")
    if r.status_code >= 400:
        if any(w in lowered for w in ("nsfw", "safety", "flagged", "not allowed")):
            raise RefusalError(f"request refused ({r.status_code})")
        raise PermanentError(f"request rejected ({r.status_code}): {text}")
    data = r.json()
    if not data.get("success", True):
        raise TransientError(f"call did not succeed: {text}")
    return data.get("result") or {}


class CloudflareAdapter:
    name = NAME
    hosted = True

    def __init__(self, client: httpx.Client | None = None):
        cfg = settings.load_yaml("providers.yaml").get(NAME, {})
        self.model = cfg.get("model", "@cf/black-forest-labs/flux-1-schnell")
        self.steps = int(cfg.get("steps", 4))
        self.units = float(cfg.get("units_per_image", 57.6))
        self.timeout = float(cfg.get("timeout_s", 60))
        self.client = client or httpx.Client()

    def configured(self) -> bool:
        return configured()

    def generate(self, prompt: str) -> bytes:
        result = _post(self.client, self.model, {"prompt": prompt[:2048], "steps": self.steps}, self.timeout)
        image = result.get("image")
        if not image:
            raise TransientError("no image in response")
        return base64.b64decode(image)


@dataclass
class TextAnswer:
    content: str
    tokens_in: int
    tokens_out: int
    neurons: float


def strip_fences(text: str) -> str:
    """Hosted models often wrap JSON in ```json fences; the planner wants the bare object."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


class CloudflareText:
    """Chat completion on a Workers AI text model (the hosted planner)."""
    name = TEXT

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client()

    def configured(self) -> bool:
        return configured()

    def chat(self, cfg: dict, messages: list[dict]) -> TextAnswer:
        body = {"messages": messages, **cfg.get("options", {})}
        if not cfg.get("think", False):
            body["chat_template_kwargs"] = {"enable_thinking": False}
        result = _post(self.client, cfg["model"], body, float(cfg.get("timeout_s", 60)))
        choices = result.get("choices") or []
        if choices:
            content = (choices[0].get("message") or {}).get("content") or ""
        else:
            content = result.get("response") if isinstance(result.get("response"), str) else ""
        if not content.strip():
            raise TransientError("empty answer from the hosted model")
        usage = result.get("usage") or {}
        t_in, t_out = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        neurons = usage.get("neurons")
        if neurons is None:  # estimate with the configured rate when Cloudflare does not report it
            rate = cfg.get("neurons_per_m_tokens", {})
            neurons = t_in * float(rate.get("in", 0)) / 1e6 + t_out * float(rate.get("out", 0)) / 1e6
        return TextAnswer(strip_fences(content), t_in, t_out, float(neurons))


class CloudflareSpeech:
    """Speech to text with Whisper on Workers AI. Takes WAV bytes."""
    name = SPEECH

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client()

    def configured(self) -> bool:
        return configured()

    def transcribe(self, cfg: dict, audio: bytes, seconds: float) -> tuple[str, float]:
        body = {"audio": base64.b64encode(audio).decode("ascii"), "task": "transcribe",
                "language": cfg.get("language", "bn"), "vad_filter": True}
        if cfg.get("initial_prompt"):
            body["initial_prompt"] = cfg["initial_prompt"]
        result = _post(self.client, cfg["model"], body, float(cfg.get("timeout_s", 60)))
        units = float(cfg.get("units_per_audio_minute", 46.63)) * max(seconds, 1.0) / 60
        return (result.get("text") or "").strip(), units
