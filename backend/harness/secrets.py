"""API keys in Windows Credential Manager (through keyring). Never in files, the DB or logs."""
from __future__ import annotations

import keyring

from harness import settings

KNOWN = ("cloudflare_api_token", "cloudflare_account_id", "hf_token")
_seen: set[str] = set()


def get(name: str) -> str | None:
    value = keyring.get_password(settings.KEYRING_SERVICE, name)
    if value and name.endswith("token"):
        _seen.add(value)
    return value


def set(name: str, value: str) -> None:  # noqa: A001 - mirrors keyring's verb
    keyring.set_password(settings.KEYRING_SERVICE, name, value)
    if name.endswith("token"):
        _seen.add(value)


def forget_cache() -> None:
    _seen.clear()


def redact(text: str) -> str:
    if not text:
        return text
    for name in KNOWN:
        if name.endswith("token"):
            get(name)
    for value in sorted(_seen, key=len, reverse=True):
        if value and len(value) >= 8:
            text = text.replace(value, "***")
    return text
