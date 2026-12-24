"""Hugging Face Inference Providers adapter. Skipped unless an hf_token secret is stored."""
from __future__ import annotations

import httpx

from harness import secrets, settings
from harness.errors import PermanentError, ProviderConfigError, QuotaError, TransientError

NAME = "hf_inference"


class HuggingFaceAdapter:
    name = NAME
    hosted = True

    def __init__(self, client: httpx.Client | None = None):
        cfg = settings.load_yaml("providers.yaml").get(NAME, {})
        self.model = cfg.get("model", "black-forest-labs/FLUX.1-schnell")
        self.units = float(cfg.get("units_per_image", 0))
        self.timeout = float(cfg.get("timeout_s", 60))
        self.client = client or httpx.Client()

    def configured(self) -> bool:
        return bool(secrets.get("hf_token"))

    def generate(self, prompt: str) -> bytes:
        token = secrets.get("hf_token")
        if not token:
            raise ProviderConfigError("Hugging Face token is not stored")
        url = f"https://router.huggingface.co/hf-inference/models/{self.model}"
        try:
            r = self.client.post(url, json={"inputs": prompt[:2000]}, headers={"Authorization": f"Bearer {token}"},
                                 timeout=self.timeout)
        except httpx.TimeoutException as exc:
            raise TransientError("timeout") from exc
        except httpx.HTTPError as exc:
            raise TransientError(f"network error: {type(exc).__name__}") from exc
        if r.status_code in (402, 429):
            raise QuotaError(f"credit or rate limit ({r.status_code})")
        if r.status_code in (401, 403):
            raise ProviderConfigError(f"token rejected ({r.status_code})")
        if r.status_code >= 500:
            raise TransientError(f"server error {r.status_code}")
        if r.status_code >= 400:
            raise PermanentError(f"request rejected ({r.status_code})")
        return r.content


class LocalCPUGenerator:
    """Optional offline generator (ComfyUI CPU mode or FastSD CPU). Disabled in this milestone."""
    name = "local_cpu_sd15_lcm"
    hosted = False
    model = "sd15-lcm"
    units = 0.0

    def configured(self) -> bool:
        return False

    def generate(self, prompt: str) -> bytes:
        raise ProviderConfigError("the local CPU generator is not installed")
