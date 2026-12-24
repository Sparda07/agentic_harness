"""Deliverables: read, edit text (re-render only), regenerate, approve into the library, reject; files."""
from __future__ import annotations

import hashlib
import json
import random
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from harness import db, events, filestore, orchestrator, queue, settings
from harness.api.deps import get_conn, one
from harness.core.guardrails import Guardrails
from harness.core.registry import load
from harness.models import ContentPlan, Concept, ImageDeliverableSpec
from harness.render import templates
from harness.tools import plan as plan_tools
from harness.api.routes_jobs import deliverable_summary

router = APIRouter(tags=["deliverables"])
EDITABLE = ("pending_review", "editing", "rejected", "failed")
TEXT_FIELDS = ("headline", "subline", "cta", "caption", "hashtags")
SKELETON_KEYS = ("id", "platform", "platforms", "size", "language", "visual_source", "template_id", "story",
                 "variant_of", "slide", "slides")


class Edit(BaseModel):
    headline: Optional[str] = None
    subline: Optional[str] = None
    cta: Optional[str] = None
    caption: Optional[str] = None
    hashtags: Optional[list[str]] = None
    template_id: Optional[str] = Field(default=None, description="Design, one of templates.available()")
    story: Optional[bool] = None
    remember: bool = False


class Variants(BaseModel):
    count: int = Field(default=2, ge=1, le=3)


class Regenerate(BaseModel):
    part: Literal["background", "all"] = "background"
    seed: Optional[int] = Field(default=None, ge=1)


class Review(BaseModel):
    note: str = ""
    override_reason: str = ""
    remember: bool = False


def _row(conn, did: str) -> dict:
    return one(conn, "SELECT * FROM deliverable WHERE id=?", (did,), "deliverable")


def _job(conn, job_id: str) -> dict:
    return one(conn, "SELECT * FROM job WHERE id=?", (job_id,), "job")


def _busy(conn, did: str) -> None:
    if orchestrator.has_live_tasks(conn, did):
        raise HTTPException(409, {"message": "This post is still being generated. Wait for it to finish."})


@router.get("/deliverables/{did}")
def get_deliverable(did: str, conn=Depends(get_conn)):
    row = _row(conn, did)
    out = deliverable_summary(conn, row)
    out.update({"job_id": row["job_id"], "spec": json.loads(row["spec"]), "qc_report": json.loads(row["qc_report"] or "null"),
                "layout": json.loads(row["layout"] or "null"), "background": json.loads(row["background"] or "null"),
                "regen_count": row["regen_count"],
                "reviews": [dict(r) for r in conn.execute(
                    "SELECT action, note, at FROM review_event WHERE deliverable_id=? ORDER BY at", (did,))]})
    return out


def _note(conn, brand_id: str, spec: ImageDeliverableSpec, kind: str, text: str, review_id: str | None = None) -> None:
    conn.execute("INSERT INTO feedback_note(id, brand_id, review_event_id, language, platform, kind, text, created_at)"
                 " VALUES (?,?,?,?,?,?,?,?)", (db.new_id("fn_"), brand_id, review_id, spec.language, None, kind,
                                               text[:400], db.now()))


@router.patch("/deliverables/{did}", status_code=202)
def edit(did: str, body: Edit, conn=Depends(get_conn)):
    row = _row(conn, did)
    if row["status"] not in EDITABLE:
        raise HTTPException(409, {"message": f"A post in status '{row['status']}' cannot be edited"})
    _busy(conn, did)
    changes = body.model_dump(exclude_none=True, exclude={"remember"})
    if not changes:
        raise HTTPException(422, {"errors": [{"field": "body", "message": "Nothing to change"}]})
    if "template_id" in changes and changes["template_id"] not in templates.available():
        raise HTTPException(422, {"errors": [{"field": "template_id", "message": "Unknown design. Choose one of: "
                                              + ", ".join(templates.available())}]})
    try:
        spec = ImageDeliverableSpec.model_validate({**json.loads(row["spec"]), **changes})
    except ValidationError as e:
        from harness.api.app import field_errors
        raise HTTPException(422, {"errors": field_errors(e.errors())})
    job = _job(conn, row["job_id"])
    brief = orchestrator.brief_for(conn, row["job_id"])
    guard = Guardrails(conn, db.loads(job["brand_snapshot"]) or {})
    concept = Concept(title=brief.product[:100], hook=brief.message[:180], idea=brief.message[:280])
    warnings = [{"rule": r.rule, "evidence": r.evidence}
                for r in guard.check_plan(ContentPlan(concept=concept, deliverables=[spec]), brief) if r.outcome != "pass"]
    conn.execute("UPDATE deliverable SET spec=?, status='editing', updated_at=? WHERE id=?",
                 (spec.model_dump_json(), db.now(), did))
    words = {k: v for k, v in changes.items() if k in TEXT_FIELDS}
    if body.remember and words:
        text = "; ".join(f"Preferred {k}: {v if isinstance(v, str) else ' '.join(v)}" for k, v in words.items())
        _note(conn, brief.brand_id, spec, "edit", text)
    background = json.loads(row["background"] or "null")
    ids = (orchestrator.add_rerender(conn, row["job_id"], did) if background and background.get("path")
           else orchestrator.add_chain(conn, row["job_id"], did))
    events.emit(conn, row["job_id"], "deliverable_edited", {"deliverable_id": did, "fields": sorted(changes)})
    return {"queued": ids, "warnings": warnings}


@router.post("/deliverables/{did}/variants", status_code=202)
def variants(did: str, body: Variants, conn=Depends(get_conn)):
    row = _row(conn, did)
    try:
        ids = orchestrator.add_variants(conn, row["job_id"], did, body.count)
    except orchestrator.TooManyVariants as e:
        raise HTTPException(409, {"message": f"{e}. Choose one of them, or start a new post."})
    return {"deliverable_ids": ids}


@router.post("/deliverables/{did}/regenerate", status_code=202)
def regenerate(did: str, body: Regenerate, conn=Depends(get_conn)):
    row = _row(conn, did)
    if row["status"] == "approved":
        raise HTTPException(409, {"message": "An approved post is locked"})
    _busy(conn, did)
    seed = body.seed or random.randint(1, 2**31 - 1)
    if body.part == "background":
        ids = orchestrator.add_chain(conn, row["job_id"], did, seed=seed)
    else:
        brief = orchestrator.brief_for(conn, row["job_id"])
        spec = ImageDeliverableSpec.model_validate_json(row["spec"]).model_dump()
        sk = {k: spec[k] for k in SKELETON_KEYS}  # this post's own frame, so new words land on this post (or alternative)
        ids = [queue.add_task(conn, row["job_id"], "plan.details", load(conn).get("plan.details").lane,
                              {"brief": brief.model_dump(), "skeletons": [sk], "regenerate": True},
                              deliverable_id=did)]
        conn.execute("UPDATE deliverable SET status='generating', updated_at=? WHERE id=?", (db.now(), did))
        conn.execute("UPDATE job SET status='running', updated_at=? WHERE id=?", (db.now(), row["job_id"]))
    events.emit(conn, row["job_id"], "deliverable_regenerating", {"deliverable_id": did, "part": body.part, "by": "user"})
    return {"queued": ids, "seed": seed}


def _blocking_failures(row: dict) -> list[str]:
    qc = json.loads(row["qc_report"] or "null") or {}
    rules = [c["name"] for c in qc.get("checks", []) if c.get("severity") == "blocking" and c.get("passed") is False]
    rules += [f["check"] for f in json.loads(row["flags"] or "[]")]
    return list(dict.fromkeys(rules))


def _provenance(conn, row: dict, job: dict, files: list[dict], override: str) -> dict:
    snapshot = db.loads(job["brand_snapshot"]) or {}
    task_ids = [r["id"] for r in conn.execute("SELECT id FROM task WHERE job_id=?", (job["id"],))] or [""]
    marks = ",".join("?" * len(task_ids))
    calls = [dict(r) for r in conn.execute(
        f"SELECT DISTINCT provider, model_version, prompt_version FROM provider_call WHERE task_id IN ({marks})"
        f" AND outcome IN ('ok','cache_hit')", task_ids)]
    return {
        "deliverable_id": row["id"], "job_id": job["id"], "approved_at": db.now(),
        "brand": {"id": snapshot.get("brand_id"), "name": snapshot.get("brand_name"),
                  "profile_version": snapshot.get("profile_version")},
        "brief": orchestrator.brief_for(conn, job["id"]).model_dump(),
        "spec": json.loads(row["spec"]), "background": json.loads(row["background"] or "null"),
        "models_and_providers": calls, "qc_report": json.loads(row["qc_report"] or "null"),
        "flags": json.loads(row["flags"] or "[]"), "override_reason": override or None,
        "fallback_notes": json.loads(row["fallback_notes"] or "[]"),
        "settings_version": job["settings_version"], "files": files,
        "note": "AI-assisted image. Check each platform's rules on labelling AI-generated content before posting.",
    }


@router.post("/deliverables/{did}/approve")
def approve(did: str, body: Review, conn=Depends(get_conn)):
    row = _row(conn, did)
    if row["status"] != "pending_review":
        raise HTTPException(409, {"message": f"Only a post waiting for review can be approved (now: {row['status']})"})
    failures = _blocking_failures(row)
    if failures and not body.override_reason.strip():
        raise HTTPException(422, {"errors": [{"field": "override_reason",
                                              "message": "A blocking check failed (" + ", ".join(failures) +
                                                         "). Write why it is fine to approve anyway."}]})
    job = _job(conn, row["job_id"])
    snapshot = db.loads(job["brand_snapshot"]) or {}
    guard = Guardrails(conn, snapshot)
    for rule in failures:
        guard.override(job["id"], did, rule, body.override_reason)
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    folder = filestore.inside_data(filestore.library_dir(snapshot.get("brand_id", "brand"), month, did))
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for a in conn.execute("SELECT path, width, height, platform FROM asset WHERE deliverable_id=?", (did,)):
        src = filestore.inside_data(a["path"])
        dst = folder / src.name
        shutil.copy2(src, dst)
        files.append({"file": dst.name, "width": a["width"], "height": a["height"], "platform": a["platform"],
                      "sha256": hashlib.sha256(dst.read_bytes()).hexdigest()})
    spec = json.loads(row["spec"])
    (folder / "caption.txt").write_text(f"{spec.get('caption', '')}\n\n{' '.join(spec.get('hashtags', []))}\n",
                                        encoding="utf-8")
    filestore.write_atomic(folder / "provenance.json", json.dumps(
        _provenance(conn, row, job, files, body.override_reason), ensure_ascii=False, indent=2).encode("utf-8"))
    rid = db.new_id("rv_")
    conn.execute("INSERT INTO review_event(id, deliverable_id, action, note, at) VALUES (?,?,?,?,?)",
                 (rid, did, "approved", body.note or None, db.now()))
    conn.execute("UPDATE deliverable SET status='approved', updated_at=? WHERE id=?", (db.now(), did))
    events.emit(conn, job["id"], "deliverable_approved", {"deliverable_id": did})
    set_aside = _set_aside_other_options(conn, job["id"], did)
    orchestrator.refresh(conn, job["id"])
    return {"status": "approved", "library_path": str(folder), "set_aside": set_aside}


def _set_aside_other_options(conn, job_id: str, did: str) -> list[str]:
    """Once one option of a post is saved, the other finished options of it are rejected (still-running ones are
    left to finish)."""
    root, alternatives = orchestrator.option_group(conn, did)
    out = []
    for other in [root, *alternatives]:
        if other == did:
            continue
        if conn.execute("SELECT status FROM deliverable WHERE id=?", (other,)).fetchone()["status"] not in \
                ("pending_review", "failed"):
            continue
        conn.execute("INSERT INTO review_event(id, deliverable_id, action, note, at) VALUES (?,?,?,?,?)",
                     (db.new_id("rv_"), other, "rejected", "Another option of this post was saved", db.now()))
        conn.execute("UPDATE deliverable SET status='rejected', updated_at=? WHERE id=?", (db.now(), other))
        events.emit(conn, job_id, "deliverable_rejected", {"deliverable_id": other, "reason": "other_option_saved"})
        out.append(other)
    return out


@router.post("/deliverables/{did}/reject")
def reject(did: str, body: Review, conn=Depends(get_conn)):
    row = _row(conn, did)
    if row["status"] not in ("pending_review", "failed"):
        raise HTTPException(409, {"message": f"A post in status '{row['status']}' cannot be rejected"})
    rid = db.new_id("rv_")
    conn.execute("INSERT INTO review_event(id, deliverable_id, action, note, at) VALUES (?,?,?,?,?)",
                 (rid, did, "rejected", body.note or None, db.now()))
    conn.execute("UPDATE deliverable SET status='rejected', updated_at=? WHERE id=?", (db.now(), did))
    if body.remember and body.note.strip():
        brand = orchestrator.brief_for(conn, row["job_id"]).brand_id
        _note(conn, brand, ImageDeliverableSpec.model_validate_json(row["spec"]), "reject", body.note, rid)
    events.emit(conn, row["job_id"], "deliverable_rejected", {"deliverable_id": did})
    orchestrator.refresh(conn, row["job_id"])
    return {"status": "rejected"}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: str, conn=Depends(get_conn)):
    a = one(conn, "SELECT path, mime FROM asset WHERE id=?", (asset_id,), "asset")
    path = filestore.inside_data(a["path"])
    if not path.exists():
        raise HTTPException(404, "file missing")
    return FileResponse(path, media_type=a["mime"], headers={"Cache-Control": "no-cache"})


def _library_root() -> Path:
    return settings.DATA / "library"


@router.get("/library")
def library(brand_id: str | None = None):
    root = _library_root()
    items = []
    for prov in root.glob("*/*/*/provenance.json") if root.exists() else []:
        try:
            p = json.loads(prov.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if brand_id and p.get("brand", {}).get("id") != brand_id:
            continue
        rel = prov.parent.relative_to(root).as_posix()
        items.append({"deliverable_id": p.get("deliverable_id"), "brand": p.get("brand"),
                      "approved_at": p.get("approved_at"), "headline": p.get("spec", {}).get("headline"),
                      "caption": p.get("spec", {}).get("caption"), "hashtags": p.get("spec", {}).get("hashtags"),
                      "files": [{**f, "url": f"/library/files/{rel}/{f['file']}"} for f in p.get("files", [])],
                      "provenance_url": f"/library/files/{rel}/provenance.json"})
    return sorted(items, key=lambda i: i.get("approved_at") or "", reverse=True)


@router.get("/library/files/{path:path}")
def library_file(path: str):
    root = _library_root().resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(target)
