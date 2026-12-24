"""qc.image: checks every exported file of a deliverable, then moves it along its lifecycle.

Checks (docs/workflows/image-generation-workflow.md, "Image checks"):
  picture_not_blank  blocking  the picture decodes and is not flat       -> regenerate with a new seed (max 2)
  decodes            blocking  each final file opens                     -> flag
  exact_size         blocking  each final file has its preset size       -> flag
  logo_present       blocking  the logo box differs from the picture     -> flag
  text_fits          blocking  layout report says nothing overflowed     -> flag for edit
  banned_words       blocking  rendered text and caption vs the QC rules -> flag for edit
  brand_palette      warning   a dominant colour is near a brand colour
  picture_quality    human     odd hands, unwanted text, artifacts      -> the reviewer decides

Lifecycle (Stage 8): pass or warnings only -> pending_review. A blocking picture failure -> generating again
with a new seed while attempts remain, else pending_review flagged. Any other blocking failure ->
pending_review flagged for edit. The file is never silently changed to hide a failure.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Literal, Optional

from PIL import Image, ImageChops, ImageStat
from pydantic import BaseModel

from harness import db, filestore, settings
from harness.core.guardrails import _contains
from harness.core.registry import TaskContext, tool
from harness.imaging import processor
from harness.render import templates
from harness.tools.image import design_for, export_sizes, load_spec

LOGO_MIN_DIFF = 10      # mean absolute difference in the logo box, 0-255
PALETTE_DISTANCE = 70   # RGB distance to count as "a brand colour"
PALETTE_MIN_SHARE = 0.10
PICTURE_CHECKS = {"picture_not_blank"}
EDIT_CHECKS = {"text_fits", "banned_words"}


class Check(BaseModel):
    name: str
    severity: Literal["blocking", "warning", "human", "info"]
    passed: Optional[bool]          # None: not checked by a machine
    evidence: str = ""
    size: Optional[str] = None


class QCReport(BaseModel):
    deliverable_id: str
    checks: list[Check]

    def blocking_failures(self) -> list[Check]:
        return [c for c in self.checks if c.severity == "blocking" and c.passed is False]


def _hex(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _dominant(path: Path, n: int = 8) -> list[tuple[float, tuple[int, int, int]]]:
    with Image.open(path) as im:
        small = im.convert("RGB").resize((108, int(108 * im.height / im.width)))
    q = small.quantize(colors=n, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()
    total = small.width * small.height
    return sorted(((count / total, tuple(pal[i * 3:i * 3 + 3])) for count, i in q.getcolors()), reverse=True)


def _palette_check(path: Path, palette: list[str], size: str) -> Check:
    if not palette:
        return Check(name="brand_palette", severity="warning", passed=None, evidence="no brand palette", size=size)
    brand = [_hex(c) for c in palette]
    best = None
    for share, rgb in _dominant(path):
        if share < PALETTE_MIN_SHARE:
            continue
        dist = min(math.dist(rgb, b) for b in brand)
        if best is None or dist < best[0]:
            best = (dist, share, rgb)
    ok = best is not None and best[0] <= PALETTE_DISTANCE
    ev = (f"closest dominant colour #{best[2][0]:02X}{best[2][1]:02X}{best[2][2]:02X} "
          f"({best[1]:.0%} of the image) is {best[0]:.0f} from the brand palette") if best else "no dominant colour"
    return Check(name="brand_palette", severity="warning", passed=ok, evidence=ev, size=size)


def _logo_check(final: Path, crop: Path, box: list[int] | None, size: str, has_mark: bool = True) -> Check:
    if not has_mark:
        return Check(name="logo_present", severity="info", passed=True,
                     evidence="this brand has no logo or name mark", size=size)
    if not box or box[2] <= 0 or box[3] <= 0:
        return Check(name="logo_present", severity="blocking", passed=False, evidence="no logo box in the layout",
                     size=size)
    x, y, w, h = box
    with Image.open(final) as a, Image.open(crop) as b:
        region = (x, y, x + w, y + h)
        diff = ImageChops.difference(a.convert("RGB").crop(region), b.convert("RGB").crop(region))
        mad = sum(ImageStat.Stat(diff).mean) / 3
    return Check(name="logo_present", severity="blocking", passed=mad > LOGO_MIN_DIFF,
                 evidence=f"logo box differs from the picture by {mad:.1f} (needs > {LOGO_MIN_DIFF})", size=size)


def _banned_check(spec, snapshot: dict) -> Check:
    words = list(dict.fromkeys([*settings.load_yaml("guardrails.yaml").get("banned_words", []),
                                *snapshot.get("qc_rules", {}).get("banned_words", [])]))
    footer = snapshot.get("render_pack", {}).get("footer", "")
    texts = {"headline": spec.headline, "subline": spec.subline, "cta": spec.cta, "footer": footer,
             "caption": spec.caption, "hashtags": " ".join(spec.hashtags)}
    found = [f"{w} ({where})" for where, t in texts.items() for w in words if t and _contains(t, w)]
    return Check(name="banned_words", severity="blocking", passed=not found,
                 evidence=("found: " + ", ".join(found)) if found else "none found")


def run_checks(ctx: TaskContext, row: dict, spec) -> QCReport:
    checks: list[Check] = []
    background = json.loads(row["background"] or "null") or {}
    bg_path = Path(background.get("path") or "")
    try:
        info = processor.verify(bg_path)
        checks.append(Check(name="picture_not_blank", severity="blocking", passed=True,
                            evidence=f"{info.width}x{info.height}, variation {info.stddev:.1f}"))
        picture_ok = True
    except (processor.ImageRejected, FileNotFoundError, OSError) as e:
        checks.append(Check(name="picture_not_blank", severity="blocking", passed=False, evidence=str(e)))
        picture_ok = False

    layout = json.loads(row["layout"] or "null") or {}
    assets = {(a["width"], a["height"]): dict(a) for a in
              ctx.conn.execute("SELECT * FROM asset WHERE deliverable_id=?", (row["id"],)).fetchall()}
    palette = ctx.brand_snapshot.get("qc_rules", {}).get("palette", [])
    rp = ctx.brand_snapshot.get("render_pack", {})
    has_mark = bool(rp.get("logo_light") or rp.get("logo_dark") or rp.get("wordmark"))
    design = design_for(spec, rp)
    for _platform, w, h in export_sizes(spec):
        key = f"{w}x{h}"
        asset = assets.get((w, h))
        path = Path(asset["path"]) if asset else None
        try:
            if path is None:
                raise FileNotFoundError("no exported file")
            filestore.inside_data(path)
            with Image.open(path) as im:
                im.load()
                actual = im.size
            checks.append(Check(name="decodes", severity="blocking", passed=True, evidence="opens", size=key))
        except Exception as e:  # noqa: BLE001
            checks.append(Check(name="decodes", severity="blocking", passed=False, evidence=str(e), size=key))
            continue
        checks.append(Check(name="exact_size", severity="blocking", passed=actual == (w, h),
                            evidence=f"{actual[0]}x{actual[1]}, preset {key}", size=key))
        lay = layout.get(key) or {}
        over = lay.get("overflow")
        checks.append(Check(name="text_fits", severity="blocking", passed=over is False,
                            evidence="fits" if over is False else
                            (f"text did not fit at the minimum size {lay.get('min_sizes', {})}" if over else
                             "no layout report"), size=key))
        if picture_ok:
            pw, ph = templates.picture_box(design, w, h)  # the picture as the design placed it
            crop = processor.crop_to(bg_path, pw, ph, ctx.task_dir / f"crop_{key}.png")
            checks.append(_logo_check(path, crop, lay.get("logo_box"), key, has_mark=has_mark))
        checks.append(_palette_check(path, palette, key))
    checks.append(_banned_check(spec, ctx.brand_snapshot))
    checks.append(Check(name="picture_quality", severity="human", passed=None,
                        evidence="Look for odd hands or faces, unwanted text and artifacts before approving"))
    return QCReport(deliverable_id=row["id"], checks=checks)


def _flag(c: Check, action: str) -> dict:
    return {"check": c.name, "size": c.size, "action": action, "evidence": c.evidence}


@tool("qc.image")
def qc_image(ctx: TaskContext, input: dict) -> dict:
    row, spec = load_spec(ctx.conn, input["deliverable_id"])
    report = run_checks(ctx, row, spec)
    ctx.task_dir.mkdir(parents=True, exist_ok=True)
    data = report.model_dump()
    filestore.write_atomic(ctx.task_dir / "qc_report.json", json.dumps(data, ensure_ascii=False, indent=2).encode())

    failures = report.blocking_failures()
    max_regen = int(settings.load_yaml("guardrails.yaml").get("max_auto_regenerations", 2))
    picture_failed = any(c.name in PICTURE_CHECKS for c in failures)
    now = db.now()
    if picture_failed and row["regen_count"] < max_regen:
        ctx.conn.execute("UPDATE deliverable SET status='generating', qc_report=?, regen_count=regen_count+1, "
                         "updated_at=? WHERE id=?", (db.dumps(data), now, row["id"]))
        ctx.emit("deliverable_regenerating", {"deliverable_id": row["id"], "attempt": row["regen_count"] + 1,
                                              "reason": next(c.evidence for c in failures if c.name in PICTURE_CHECKS)})
        ctx.extra["regenerate"](row["id"])
        return {**data, "decision": "regenerate"}

    flags = [_flag(c, "regenerate" if c.name in PICTURE_CHECKS else "edit" if c.name in EDIT_CHECKS else "rerender")
             for c in failures]
    ctx.conn.execute("UPDATE deliverable SET status='pending_review', qc_report=?, flags=?, updated_at=? WHERE id=?",
                     (db.dumps(data), db.dumps(flags), now, row["id"]))
    ctx.emit("deliverable_ready", {"deliverable_id": row["id"], "status": "pending_review", "flagged": bool(flags)})
    return {**data, "decision": "pending_review", "flags": flags}
