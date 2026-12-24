"""Image tools: image.background (AI or template picture, no text) and image.compose."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from pathlib import Path

from harness import db, settings
from harness.core.registry import TaskContext, tool
from harness.models import ImageDeliverableSpec
from harness.providers.router import BackgroundRequest
from harness.render import templates

TAIL = "photographic, high detail, no text, no letters, no logos"
BASE_NEGATIVE = "text, letters, watermark, logo, signature, distorted hands, extra fingers"
PHONE = re.compile(r"\+?\d[\d\s\-]{6,}\d")
PRICE = re.compile(r"(?:৳|\btk\b|\btaka\b|\bbdt\b|\$)\s*[\d,]+|[\d,]+\s*(?:৳|tk\b|taka\b|bdt\b|টাকা)", re.I)
WEB = re.compile(r"\S+@\S+|https?://\S+|www\.\S+|\b[\w-]+\.(?:com|bd|org|net|edu)\b", re.I)
NO_TEXT = re.compile(r",?\s*no text(?:, no letters)?(?:, no logos)?", re.I)
STORY = ("story", 1080, 1920)
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def load_spec(conn, deliverable_id: str) -> tuple[dict, ImageDeliverableSpec]:
    row = conn.execute("SELECT * FROM deliverable WHERE id=?", (deliverable_id,)).fetchone()
    if row is None:
        raise KeyError(f"deliverable not found: {deliverable_id}")
    return dict(row), ImageDeliverableSpec.model_validate_json(row["spec"])


def export_sizes(spec: ImageDeliverableSpec) -> list[tuple[str, int, int]]:
    """(platform, width, height) for every platform the post is exported for, without duplicates."""
    limits = settings.load_yaml("platform_limits.yaml").get("platforms", {})
    seen, out = set(), []
    for pf in spec.all_platforms():
        for size in limits.get(pf, {}).get("sizes") or [spec.size]:
            if size in seen:
                continue
            seen.add(size)
            w, h = (int(x) for x in size.split("x"))
            out.append((pf, w, h))
    if spec.story and f"{STORY[1]}x{STORY[2]}" not in seen:
        out.append(STORY)
    return out


def design_for(spec: ImageDeliverableSpec, render_pack: dict, override: str | None = None) -> str:
    """The design a post is drawn with: an explicit override, else the post's own, else the brand's default."""
    return templates.resolve(override or spec.template_id or render_pack.get("template_id"))


def design_of(conn, deliverable_id: str) -> str:
    """The design a stored post is drawn with (its own, else its job's brand default)."""
    row = conn.execute("SELECT d.spec, j.brand_snapshot FROM deliverable d JOIN job j ON j.id=d.job_id WHERE d.id=?",
                       (deliverable_id,)).fetchone()
    pack = (db.loads(row["brand_snapshot"]) or {}).get("render_pack", {})
    return design_for(ImageDeliverableSpec.model_validate_json(row["spec"]), pack)


def slide_badge(spec: ImageDeliverableSpec) -> str:
    """'২/৩' on a carousel slide (Bangla digits for a Bangla post), nothing on a single post."""
    if not (spec.slide and spec.slides):
        return ""
    text = f"{spec.slide}/{spec.slides}"
    return text.translate(BN_DIGITS) if spec.language == "bn" else text


def clean_scene(scene: str, brand_names: list[str]) -> str:
    text = NO_TEXT.sub("", scene)
    for name in sorted(brand_names, key=len, reverse=True):
        if name:
            pattern = r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])" if name.isascii() else re.escape(name)
            text = re.sub(pattern, "", text, flags=re.I)
    for rx in (WEB, PRICE, PHONE):
        text = rx.sub("", text)
    text = re.sub(r"\b(call|price|phone|contact)\b", "", text, flags=re.I)
    text = re.sub(r"\s*,\s*(,\s*)+", ", ", text)
    return re.sub(r"\s{2,}", " ", text).strip(" ,")


def seed_for(deliverable_id: str, regen_count: int) -> int:
    return int(hashlib.sha256(f"{deliverable_id}:{regen_count}".encode()).hexdigest()[:8], 16)


@tool("image.background")
def image_background(ctx: TaskContext, input: dict) -> dict:
    row, spec = load_spec(ctx.conn, input["deliverable_id"])
    style = ctx.brand_snapshot.get("image_style_pack", {})
    names = ctx.brand_snapshot.get("qc_rules", {}).get("brand_names", [])
    scene = clean_scene(spec.image_prompt, names) or "a bright, welcoming scene"
    parts = [scene, style.get("style_words", "").strip(), TAIL]
    prompt = ", ".join(p for p in parts if p)
    negative = ", ".join(p for p in [BASE_NEGATIVE, style.get("negative_words", ""), spec.negative_prompt] if p)
    sizes = export_sizes(spec)
    req = BackgroundRequest(
        prompt=prompt, negative_prompt=negative, width=max(w for _, w, _ in sizes), height=max(h for _, _, h in sizes),
        seed=int(input.get("seed") or seed_for(row["id"], row["regen_count"])), out_dir=ctx.task_dir,
        template_only=spec.visual_source == "template_only")
    asset = ctx.extra["router"].generate(req, task_id=ctx.task_id, job_id=ctx.job_id)
    result = {**asdict(asset), "prompt": prompt}
    notes = [n for n in json.loads(row["fallback_notes"] or "[]") if not n.startswith("Image:")]
    if asset.fallback_note:
        notes.append(f"Image: {asset.fallback_note}")
    ctx.conn.execute("UPDATE deliverable SET background=?, fallback_notes=?, updated_at=? WHERE id=?",
                     (db.dumps(result), db.dumps(notes), db.now(), row["id"]))
    ctx.emit("task_progress", {"deliverable_id": row["id"], "step": "background",
                               "provider": asset.provider, "note": asset.fallback_note})
    return result


TEXT_SLOTS = ("headline", "subline", "cta")


@tool("image.compose")
def image_compose(ctx: TaskContext, input: dict) -> dict:
    """Crop the picture to the design's picture area at each export size and render each size (never scaled)."""
    from harness import filestore
    from harness.imaging.processor import crop_to

    row, spec = load_spec(ctx.conn, input["deliverable_id"])
    background = json.loads(row["background"] or "null") or {}
    bg_path = background.get("path")
    if not bg_path or not Path(bg_path).exists():
        raise RuntimeError(f"no background picture for {row['id']}: run image.background first")
    pack = ctx.brand_snapshot["render_pack"]
    template_id = design_for(spec, pack, input.get("template_id"))
    slots = {k: v for k, v in spec.copy_fields().items() if k in TEXT_SLOTS}
    slots["badge"] = slide_badge(spec)
    renderer = ctx.extra["renderer"]
    out_dir = filestore.deliverable_dir(ctx.job_id, row["id"])
    files, layout, assets = [], {}, []
    for platform, w, h in export_sizes(spec):
        if ctx.is_cancelled():
            raise RuntimeError("cancelled")
        pw, ph = templates.picture_box(template_id, w, h)
        cropped = crop_to(Path(bg_path), pw, ph, ctx.task_dir / f"bg_{w}x{h}.png")
        out = filestore.inside_data(out_dir / f"{platform}_{w}x{h}.png")
        report = renderer.render(template_id, slots, pack, (w, h), out, cropped)
        layout[f"{w}x{h}"] = report.to_dict()
        files.append(str(out))
        assets.append((db.new_id("as"), row["id"], str(out), "image/png", w, h,
                       hashlib.sha256(out.read_bytes()).hexdigest(), platform, db.now()))
        ctx.emit("task_progress", {"deliverable_id": row["id"], "step": "compose", "size": f"{w}x{h}"})
    ctx.conn.execute("DELETE FROM asset WHERE deliverable_id=?", (row["id"],))
    ctx.conn.executemany("INSERT INTO asset(id, deliverable_id, path, mime, width, height, sha256, platform, created_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", assets)
    ctx.conn.execute("UPDATE deliverable SET layout=?, updated_at=? WHERE id=?",
                     (db.dumps(layout), db.now(), row["id"]))
    return {"files": files, "layout": layout, "template_id": template_id}
