"""Jobs: list, detail, live events (SSE), cancel, the manual plan form, ZIP download and the trace."""
from __future__ import annotations

import asyncio
import io
import json
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import ValidationError

from harness import db, events, filestore, orchestrator
from harness.api.deps import get_conn, one
from harness.core.guardrails import Guardrails
from harness.core.registry import load_recipe
from harness.models import ContentPlan, ImageDeliverableSpec
from harness.render import templates
from harness.tools import plan as plan_tools
from harness.tools.image import design_of

router = APIRouter(tags=["jobs"])
TERMINAL = ("needs_review", "completed", "partially_failed", "failed", "cancelled")


def _job(conn, job_id: str) -> dict:
    return one(conn, "SELECT * FROM job WHERE id=?", (job_id,), "job")


def deliverable_summary(conn, row: dict) -> dict:
    spec = json.loads(row["spec"] or "{}")
    assets = [dict(a) for a in conn.execute(
        "SELECT id, width, height, platform, sha256 FROM asset WHERE deliverable_id=? ORDER BY width, height DESC",
        (row["id"],))]
    for a in assets:
        a["url"] = f"/assets/{a['id']}/file?v={(a.pop('sha256') or '')[:8]}"
    design = design_of(conn, row["id"])
    return {"id": row["id"], "post": spec.get("id"), "language": spec.get("language"), "status": row["status"],
            "headline": spec.get("headline"), "flags": json.loads(row["flags"] or "[]"),
            "fallback_notes": json.loads(row["fallback_notes"] or "[]"), "assets": assets,
            "live": orchestrator.has_live_tasks(conn, row["id"]),
            "design": design, "design_name": templates.display_name(design), "story": bool(spec.get("story")),
            "slide": spec.get("slide") or 0, "slides": spec.get("slides") or 0, "variant_of": spec.get("variant_of") or ""}


@router.get("/jobs")
def list_jobs(limit: int = 50, conn=Depends(get_conn)):
    rows = conn.execute(
        "SELECT j.id, j.status, j.needs, j.created_at, j.updated_at, c.brand_id, c.brief FROM job j"
        " JOIN campaign c ON c.id=j.campaign_id ORDER BY j.created_at DESC, j.rowid DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        brief = json.loads(r["brief"])
        counts = {s: n for s, n in conn.execute(
            "SELECT status, COUNT(*) FROM deliverable WHERE job_id=? GROUP BY status", (r["id"],))}
        out.append({"id": r["id"], "status": r["status"], "needs": r["needs"], "created_at": r["created_at"],
                    "updated_at": r["updated_at"], "brand_id": r["brand_id"], "product": brief.get("product"),
                    "language": brief.get("language"), "platforms": brief.get("platforms"), "deliverables": counts})
    return out


@router.get("/jobs/{job_id}")
def get_job(job_id: str, conn=Depends(get_conn)):
    _job(conn, job_id)
    status = orchestrator.refresh(conn, job_id)
    job = _job(conn, job_id)
    brief = orchestrator.brief_for(conn, job_id)
    tasks = [dict(r) for r in conn.execute(
        "SELECT id, type, lane, status, attempts, error, error_kind, deliverable_id, created_at, updated_at"
        " FROM task WHERE job_id=? ORDER BY created_at, rowid", (job_id,))]
    ds = [deliverable_summary(conn, dict(r)) for r in conn.execute(
        "SELECT * FROM deliverable WHERE job_id=? ORDER BY id", (job_id,))]
    return {"id": job_id, "status": status, "needs": job["needs"], "created_at": job["created_at"],
            "updated_at": job["updated_at"], "campaign_id": job["campaign_id"], "brief": brief.model_dump(),
            "steps_used": job["steps_used"], "tasks": tasks, "deliverables": ds,
            "last_event_id": (events.since(conn, job_id, 0) or [{"id": 0}])[-1]["id"]}


def _sse(e: dict) -> str:
    data = json.dumps({**(e["data"] or {}), "at": e["at"]}, ensure_ascii=False)
    return f"id: {e['id']}\nevent: {e['type']}\ndata: {data}\n\n"


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request, follow: bool = True, last_id: int = 0,
                     last_event_id: str | None = Header(default=None, alias="Last-Event-ID")):
    conn = db.connect()
    try:
        _job(conn, job_id)
    except HTTPException:
        conn.close()
        raise
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else last_id

    async def stream():
        last, quiet = start, 0.0
        try:
            yield "retry: 3000\n\n"
            while True:
                batch = events.since(conn, job_id, last)
                for e in batch:
                    last = e["id"]
                    yield _sse(e)
                if not follow or await request.is_disconnected():
                    break
                quiet = 0.0 if batch else quiet + 0.5
                if quiet >= 15:
                    quiet = 0.0
                    yield ": ping\n\n"
                await asyncio.sleep(0.5)
        finally:
            conn.close()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: str, conn=Depends(get_conn)):
    _job(conn, job_id)
    orchestrator.cancel(conn, job_id)
    return {"job_id": job_id, "status": orchestrator.job_status(conn, job_id)}


@router.get("/jobs/{job_id}/plan")
def plan_form(job_id: str, conn=Depends(get_conn)):
    """The manual plan form, prefilled: the current plan if there is one, else copy built from the brief."""
    _job(conn, job_id)
    brief = orchestrator.brief_for(conn, job_id)
    sks = plan_tools.skeletons(brief)
    fallback = plan_tools.build_fallback_plan(brief, sks)
    current = {json.loads(r["spec"])["id"]: json.loads(r["spec"]) for r in
               conn.execute("SELECT spec FROM deliverable WHERE job_id=?", (job_id,))}
    if current:
        fallback.deliverables = [ImageDeliverableSpec.model_validate(current.get(d.id, d.model_dump()))
                                 for d in fallback.deliverables]
    return fallback.model_dump()


@router.post("/jobs/{job_id}/plan", status_code=202)
def submit_plan(job_id: str, body: dict, conn=Depends(get_conn)):
    job = _job(conn, job_id)
    brief = orchestrator.brief_for(conn, job_id)
    sks = {s["id"]: s for s in plan_tools.skeletons(brief)}
    try:
        plan = ContentPlan.model_validate(body)
        # Ids, platforms, sizes and languages come from the brief; the picture source is the user's choice.
        fixed = [ImageDeliverableSpec.model_validate(
                     {**d.model_dump(), **{k: v for k, v in sks[d.id].items() if k != "visual_source"}})
                 for d in plan.deliverables if d.id in sks]
    except ValidationError as e:
        from harness.api.app import field_errors
        raise HTTPException(422, {"errors": field_errors(e.errors())})
    if len(fixed) != len(sks):
        raise HTTPException(422, {"errors": [{"field": "deliverables",
                                              "message": f"Expected posts {sorted(sks)}"}]})
    plan = ContentPlan(concept=plan.concept, deliverables=fixed)
    guard = Guardrails(conn, db.loads(job["brand_snapshot"]) or {})
    failing = [r for r in guard.check_plan(plan, brief) if r.outcome != "pass"]
    if failing:
        guard.record(job_id, failing, "plan")
        raise HTTPException(422, {"errors": [{"field": "deliverables", "rule": r.rule,
                                              "message": f"{r.rule}: {json.dumps(r.evidence, ensure_ascii=False)}"}
                                             for r in failing]})
    steps = load_recipe(orchestrator.RECIPE)["plan"]
    marks = ",".join("?" * len(steps))
    conn.execute(f"UPDATE task SET status='cancelled', updated_at=? WHERE job_id=? AND type IN ({marks})"
                 " AND status IN ('waiting','queued','retry_wait')", (db.now(), job_id, *steps))
    out = plan_tools.save_plan(conn, job_id, plan)
    orchestrator.expand(conn, job_id, out, force=True)
    events.emit(conn, job_id, "plan_submitted", {"by": "user", "deliverable_ids": out["deliverable_ids"]})
    orchestrator.refresh(conn, job_id)
    return out


@router.get("/jobs/{job_id}/download")
def download(job_id: str, conn=Depends(get_conn)):
    _job(conn, job_id)
    buf = io.BytesIO()
    captions = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d in conn.execute("SELECT * FROM deliverable WHERE job_id=? AND status NOT IN ('rejected','failed',"
                              "'cancelled') ORDER BY id", (job_id,)):
            spec = json.loads(d["spec"])
            for a in conn.execute("SELECT path FROM asset WHERE deliverable_id=?", (d["id"],)):
                path = filestore.inside_data(a["path"])
                if path.exists():
                    z.write(path, f"{spec['id']}/{path.name}")
            captions.append(f"=== {spec['id']} · {', '.join(spec.get('platforms') or [spec.get('platform', '')])}"
                            f" · {d['status']} ===\n{spec.get('caption', '')}\n\n{' '.join(spec.get('hashtags', []))}\n")
        z.writestr("captions.txt", "\n".join(captions) or "No posts yet.\n")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{job_id}.zip"'})


@router.get("/jobs/{job_id}/trace")
def trace(job_id: str, conn=Depends(get_conn)):
    """What happened, step by step: tasks, model and provider calls, guardrail results, prompt files."""
    _job(conn, job_id)
    tasks = []
    for t in conn.execute("SELECT id, type, lane, status, attempts, error, error_kind, deliverable_id, created_at,"
                          " updated_at, worker_id FROM task WHERE job_id=? ORDER BY created_at, rowid", (job_id,)):
        folder = filestore.task_dir(job_id, t["id"])
        files = sorted(p.name for p in folder.glob("*.json")) if folder.exists() else []
        tasks.append({**dict(t), "files": files})
    ids = [t["id"] for t in tasks] or [""]
    marks = ",".join("?" * len(ids))
    calls = [dict(r) for r in conn.execute(
        f"SELECT id, task_id, provider, model_version, prompt_version, tokens_in, tokens_out, prompt_ref, outcome,"
        f" latency_ms, units_used, detail, at FROM provider_call WHERE task_id IN ({marks}) ORDER BY at", ids)]
    guards = [{**dict(r), "evidence": db.loads(r["evidence"])} for r in conn.execute(
        "SELECT id, task_id, deliverable_id, checkpoint, rule, result, evidence, override_reason, at"
        " FROM guardrail_event WHERE job_id=? ORDER BY at", (job_id,))]
    return {"job_id": job_id, "tasks": tasks, "provider_calls": calls, "guardrail_events": guards,
            "events": len(events.since(conn, job_id, 0))}


@router.get("/jobs/{job_id}/tasks/{task_id}/files/{name}")
def task_file(job_id: str, task_id: str, name: str, conn=Depends(get_conn)):
    """Prompt and answer files of a task, for the Traces screen. Only a real task of that job."""
    one(conn, "SELECT id FROM task WHERE id=? AND job_id=?", (task_id, job_id), "task")
    path = filestore.inside_data(filestore.task_dir(job_id, task_id) / Path(name).name)
    if path.suffix != ".json" or not path.exists():
        raise HTTPException(404, "file not found")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))
