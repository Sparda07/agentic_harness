"""Paths, ports and configuration loading.

Other modules read `settings.DATA` and `settings.CONFIG` at call time, so tests
can point them at a temporary folder with `configure()`.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = Path(os.environ.get("HARNESS_DATA", ROOT / "data"))
DEFAULT_CONFIG = Path(os.environ.get("HARNESS_CONFIG", ROOT / "config"))
TEMPLATES = ROOT / "templates"

DATA: Path = DEFAULT_DATA
CONFIG: Path = DEFAULT_CONFIG

HOST = "127.0.0.1"
API_PORT = 8000
STUDIO_PORT = 3000
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
KEYRING_SERVICE = "ai-harness"


def configure(data: Path | None = None, config: Path | None = None) -> None:
    global DATA, CONFIG
    if data is not None:
        DATA = Path(data)
    if config is not None:
        CONFIG = Path(config)


def db_path() -> Path:
    return DATA / "app.db"


def load_yaml(name: str) -> dict:
    path = CONFIG / name
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
