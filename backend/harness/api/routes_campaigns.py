"""Campaigns (checkpoint 1) and starting jobs (idempotent)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

from harness import orchestrator
from harness.api.deps import get_conn, one
from harness.core.registry import ConfigError, RecipeError
from harness.models import CampaignBrief

router = APIRouter(tags=["campaigns"])


@router.post("/campaigns", status_code=201)
def create_campaign(brief: CampaignBrief, conn=Depends(get_conn)):
    try:
        cid = orchestrator.create_campaign(conn, brief)
    except orchestrator.InputRejected as e:
        raise HTTPException(422, {"errors": [{"field": p.get("field", "brief"), "rule": p.get("rule"),
                                              "message": p.get("message") or p.get("rule")} for p in e.problems]})
    return {"campaign_id": cid, "brief": brief.model_dump()}


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, conn=Depends(get_conn)):
    c = one(conn, "SELECT * FROM campaign WHERE id=?", (campaign_id,), "campaign")
    jobs = [dict(r) for r in conn.execute(
        "SELECT id, status, created_at FROM job WHERE campaign_id=? ORDER BY created_at DESC", (campaign_id,))]
    return {"id": c["id"], "brand_id": c["brand_id"], "brief": CampaignBrief.model_validate_json(c["brief"]).model_dump(),
            "created_at": c["created_at"], "jobs": jobs}


@router.post("/campaigns/{campaign_id}/jobs")
def create_job(campaign_id: str, force: bool = False, conn=Depends(get_conn),
               idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    if not idempotency_key:
        raise HTTPException(400, "The Idempotency-Key header is required")
    one(conn, "SELECT id FROM campaign WHERE id=?", (campaign_id,), "campaign")
    try:
        job_id, created = orchestrator.create_job_for(conn, campaign_id, idempotency_key, force=force)
    except orchestrator.DuplicateJob as e:
        raise HTTPException(409, {"job_id": e.job_id,
                                  "message": "The same brief is already running. Open that job, or start again with force."})
    except orchestrator.InputRejected as e:
        raise HTTPException(422, {"errors": [{"field": p.get("field", "brief"), "message": p.get("message")}
                                             for p in e.problems]})
    if not created:
        return JSONResponse({"job_id": job_id, "created": False}, status_code=200)
    try:
        orchestrator.start_job(conn, job_id)
    except (RecipeError, ConfigError) as e:
        conn.execute("UPDATE job SET status='failed', needs=? WHERE id=?", (f"tool setup: {e}", job_id))
        raise HTTPException(503, {"job_id": job_id, "message": f"The job cannot run with the current tool setup: {e}"})
    return JSONResponse({"job_id": job_id, "created": True}, status_code=202)
