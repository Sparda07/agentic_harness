"""Post designs. Each folder in templates/ with template.html, slots.json and template.json is one design.

template.json: {"name": "<Bangla name>", "aliases": [...], "order": n,
                "picture": {"area": "full"} | {"area": "top", "share": {"square": s, "portrait": s}}}
"""
from __future__ import annotations

import json
import unicodedata
from functools import lru_cache

from harness import settings

DEFAULT = "post_classic"


@lru_cache(maxsize=None)
def _read(folder: str) -> dict:
    path = settings.TEMPLATES / folder / "template.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def available() -> list[str]:
    found = [p.name for p in settings.TEMPLATES.iterdir()
             if p.is_dir() and (p / "template.html").exists() and (p / "slots.json").exists()]
    return sorted(found, key=lambda t: (_read(t).get("order", 99), t))


def info(template_id: str) -> dict:
    return _read(template_id) if template_id in available() else {}


def display_name(template_id: str) -> str:
    return info(template_id).get("name", template_id)


def resolve(template_id: str | None) -> str:
    """A design that exists: the one asked for, else the default."""
    return template_id if template_id and template_id in available() else DEFAULT


def next_after(template_id: str | None) -> str:
    names = available()
    current = resolve(template_id)
    return names[(names.index(current) + 1) % len(names)]


def find(text: str) -> str | None:
    """The design a sentence names ("বোল্ড ডিজাইন করো"), or None."""
    t = unicodedata.normalize("NFC", text).casefold()
    for tid in available():
        meta = _read(tid)
        if any(unicodedata.normalize("NFC", n).casefold() in t for n in [meta.get("name", ""), *meta.get("aliases", [])] if n):
            return tid
    return None


def picture_box(template_id: str | None, width: int, height: int) -> tuple[int, int]:
    """Size of the picture area, placed at the top left of the canvas. Pictures arrive as 1024 squares, so a tall
    canvas (Story) shows a sharp square on top instead of a blown-up crop."""
    if height / width > 1.5:
        return width, width
    pic = info(resolve(template_id)).get("picture", {"area": "full"})
    if pic.get("area") == "top":
        share = pic.get("share", {}).get("square" if height / width < 1.1 else "portrait", 0.56)
        return width, round(height * share)
    return width, height
