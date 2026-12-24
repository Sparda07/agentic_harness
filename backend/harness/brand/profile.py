"""Brand profiles. Saving a profile increments its version; old versions stay readable."""
from __future__ import annotations

import hashlib
import re
import sqlite3
import unicodedata

from harness import db
from harness.models import (BrandColors, BrandFonts, BrandIdentity, BrandProfile, BrandVisual, BrandVisualStyle,
                            BrandVoice)


def get(conn: sqlite3.Connection, brand_id: str) -> BrandProfile | None:
    r = conn.execute("SELECT profile, profile_version FROM brand WHERE id=?", (brand_id,)).fetchone()
    if r is None or not r["profile"] or r["profile"] == "{}":
        return None
    data = db.loads(r["profile"])
    data["profile_version"] = r["profile_version"]
    return BrandProfile.model_validate(data)


def list_all(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, company_name, brand_name, profile_version FROM brand"
                        " ORDER BY id = 'general', brand_name").fetchall()  # the unbranded profile last
    return [dict(r) for r in rows]


def save(conn: sqlite3.Connection, profile: BrandProfile) -> BrandProfile:
    existing = conn.execute("SELECT profile_version FROM brand WHERE id=?", (profile.id,)).fetchone()
    version = existing["profile_version"] + 1 if existing else 1
    profile = profile.model_copy(update={"profile_version": version})
    data = profile.model_dump()
    stamp = db.now()
    conn.execute(
        "INSERT INTO brand(id, company_name, brand_name, profile_version, profile, voice, visual, rules, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET company_name=excluded.company_name,"
        " brand_name=excluded.brand_name, profile_version=excluded.profile_version, profile=excluded.profile,"
        " voice=excluded.voice, visual=excluded.visual, rules=excluded.rules, updated_at=excluded.updated_at",
        (profile.id, profile.identity.company_name, profile.identity.brand_name, version, db.dumps(data),
         db.dumps(data["voice"]), db.dumps(data["visual"]), db.dumps(data["guidelines"]), stamp),
    )
    conn.execute(
        "INSERT INTO brand_profile_history(brand_id, profile_version, profile, saved_at) VALUES (?,?,?,?)",
        (profile.id, version, db.dumps(data), stamp),
    )
    return profile


# --- general use: no brand, or a brand made from a name and changed by plain commands -------------------------

GENERAL_ID = "general"
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
NEGATIVE = "text, letters, logo, watermark, distorted faces, extra fingers, blurry"


def _visual(primary: str, secondary: str, accent: str = "#F8BD23", show_wordmark: bool = True) -> BrandVisual:
    return BrandVisual(colors=BrandColors(primary=primary, secondary=secondary, accent=accent),
                       gradient=[primary, secondary], fonts=BrandFonts(), template_id="post_classic",
                       show_wordmark=show_wordmark)


def ensure_general(conn: sqlite3.Connection) -> BrandProfile:
    """The built-in profile for posts without a brand: neutral colours, no logo, no name on the picture."""
    existing = get(conn, GENERAL_ID)
    if existing:
        return existing
    return save(conn, BrandProfile(
        id=GENERAL_ID,
        identity=BrandIdentity(company_name="", brand_name="",
                               description="No brand: write for the topic only and do not name any company."),
        visual=_visual("#22223B", "#4A4E69", show_wordmark=False),
        voice=BrandVoice(tone_words=["warm", "clear"], emoji_policy="few, optional"),
        audience="general audience in Bangladesh",
        visual_style=BrandVisualStyle(style_words="clean modern photography, natural light, warm mood",
                                      negative_words=NEGATIVE),
        data_policy="hosted_all",
    ))


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").casefold().strip()


def _name_hits(conn: sqlite3.Connection, q: str, phrase_in_name: bool):
    """(length of the matching name, brand) for every brand named in the normalised text q."""
    for row in list_all(conn):
        p = get(conn, row["id"])
        if p is None or p.id == GENERAL_ID:
            continue
        for name in {p.identity.brand_name, p.identity.company_name, *p.identity.products, p.id}:
            n = _norm(name)
            if not n:
                continue
            if len(n) <= 3:
                hit = re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", q) is not None
            else:
                hit = n in q or (phrase_in_name and len(q) >= 4 and q in n)
            if hit:
                yield len(n), p


def find(conn: sqlite3.Connection, query: str) -> BrandProfile | None:
    """The brand a plain phrase refers to: a name inside the phrase, or the phrase inside a name. Longest name wins."""
    q = _norm(query)
    hits = list(_name_hits(conn, q, phrase_in_name=True)) if q else []
    return max(hits, key=lambda h: h[0])[1] if hits else None


def named_in(conn: sqlite3.Connection, text: str) -> list[BrandProfile]:
    """Every brand whose name appears in a sentence, e.g. to keep a private brand's command off hosted models."""
    q = _norm(text)
    found = {p.id: p for _, p in _name_hits(conn, q, phrase_in_name=False)} if q else {}
    return list(found.values())


def _new_id(conn: sqlite3.Connection, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    base = slug if len(slug) >= 2 else "b-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    candidate, n = base, 2
    while conn.execute("SELECT 1 FROM brand WHERE id=?", (candidate,)).fetchone() or candidate == GENERAL_ID:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


STARTING_COLOURS = ("#1F3A5F", "#3D5A80", "#F8BD23")  # a new brand until the user or its logo says otherwise


def has_starting_colours(p: BrandProfile) -> bool:
    c = p.visual.colors
    return (c.primary, c.secondary, c.accent) == STARTING_COLOURS


def create_simple(conn: sqlite3.Connection, name: str, facts: list[str] | None = None, footer: str = "",
                  audience: str = "", description: str = "") -> BrandProfile:
    """A usable brand from just a name; everything else has a sensible default and can be changed later."""
    name = name.strip()
    if len(name) < 2:
        raise ValueError("a brand needs a name of at least 2 characters")
    for row in list_all(conn):
        if _norm(row["brand_name"]) == _norm(name):
            return get(conn, row["id"])
    return save(conn, BrandProfile(
        id=_new_id(conn, name),
        identity=BrandIdentity(company_name=name, brand_name=name, description=description, products=[name],
                               facts=[f.strip() for f in facts or [] if f.strip()]),
        visual=BrandVisual(**{**_visual(*STARTING_COLOURS[:2]).model_dump(), "footer": footer}),
        voice=BrandVoice(tone_words=["friendly", "clear"], emoji_policy="few, optional"),
        audience=audience,
        visual_style=BrandVisualStyle(style_words="clean modern photography, natural light", negative_words=NEGATIVE),
        data_policy="hosted_all",
    ))


SIMPLE_KEYS = {"name", "primary", "secondary", "accent", "footer", "add_facts", "remove_facts", "audience", "tone",
               "description", "data_policy", "logo", "show_wordmark", "style"}


def update_simple(conn: sqlite3.Connection, brand_id: str, changes: dict) -> BrandProfile:
    """Apply plain changes (colours, footer, facts, tone, name, logo...) and save a new profile version."""
    p = get(conn, brand_id)
    if p is None:
        raise KeyError(brand_id)
    unknown = set(changes) - SIMPLE_KEYS
    if unknown:
        raise ValueError(f"unknown brand change: {', '.join(sorted(unknown))}")
    data = p.model_dump()
    ident, vis, colors = data["identity"], data["visual"], data["visual"]["colors"]
    for key in ("primary", "secondary", "accent"):
        if changes.get(key):
            if not COLOR.match(changes[key]):
                raise ValueError(f"{key} must be a colour like #1F3A5F")
            colors[key] = changes[key].upper()
    if any(changes.get(k) for k in ("primary", "secondary")):
        vis["gradient"] = [colors["primary"], colors["secondary"]]
    if changes.get("name"):
        old = ident["brand_name"]
        ident["brand_name"] = ident["company_name"] = changes["name"].strip()
        ident["products"] = [changes["name"].strip(), *[x for x in ident["products"] if x != old]]
    if "footer" in changes:
        vis["footer"] = (changes["footer"] or "").strip()
    facts = [f for f in ident["facts"] if f not in set(changes.get("remove_facts") or [])]
    ident["facts"] = list(dict.fromkeys([*facts, *[f.strip() for f in changes.get("add_facts") or [] if f.strip()]]))
    if changes.get("audience"):
        data["audience"] = changes["audience"].strip()
    if changes.get("description"):
        ident["description"] = changes["description"].strip()
    if changes.get("tone"):
        data["voice"]["tone_words"] = [w.strip() for w in re.split(r"[,،]", changes["tone"]) if w.strip()]
    if changes.get("style"):
        data["visual_style"]["style_words"] = changes["style"].strip()
    if changes.get("data_policy"):
        data["data_policy"] = changes["data_policy"]
    if "logo" in changes:
        vis["logo_light"] = vis["logo_dark"] = changes["logo"] or ""
    if "show_wordmark" in changes:
        vis["show_wordmark"] = bool(changes["show_wordmark"])
    return save(conn, BrandProfile.model_validate(data))
