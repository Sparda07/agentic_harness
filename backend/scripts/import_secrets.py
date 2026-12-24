"""Copy the Cloudflare token and account id from a text file into Windows Credential Manager.

Usage: python scripts/import_secrets.py <path-to-file>
Prints only "stored" or "not found" per name, never a value.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness import secrets  # noqa: E402


def extract(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    token = re.search(r"Bearer\s+([A-Za-z0-9_\-\.]{20,})", text)
    if token:
        found["cloudflare_api_token"] = token.group(1)
    account = re.search(r"accounts/([0-9a-f]{32})", text) or re.search(r"\b([0-9a-f]{32})\b", text)
    if account:
        found["cloudflare_account_id"] = account.group(1)
    return found


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
    found = extract(text)
    for name in ("cloudflare_api_token", "cloudflare_account_id"):
        if name in found:
            secrets.set(name, found[name])
            print(f"{name}: stored")
        else:
            print(f"{name}: not found")
    return 0 if len(found) == 2 else 1


if __name__ == "__main__":
    raise SystemExit(main())
