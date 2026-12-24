"""Management Console data: health, usage, queue, tools, models, guardrails, settings history, prompts."""
from __future__ import annotations

import ctypes
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from harness import db, settings
from harness.api.deps import get_conn
from harness.core.registry import ConfigError, UnknownTool, load
from harness.providers.router import usage_today

router = APIRouter(prefix="/system", tags=["system"])
EDGE_PATHS = [Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
              Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe"]


def _ram() -> tuple[float, float]:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    try:
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        return round(stat.ullTotalPhys / 2**30, 1), round(stat.ullAvailPhys / 2**30, 1)
    except Exception:  # noqa: BLE001  not Windows
        return 0.0, 0.0


def _today_start() -> str:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="milliseconds")


@router.get("/health")
def health(conn=Depends(get_conn)):
    from harness.core.gateway import ModelGateway
    from harness.providers.cloudflare import CloudflareAdapter
    gw = ModelGateway(conn)
    h = gw.health("planner")
    hosted = gw.hosted_ready("planner")
    hosted_name = gw.hosted_role("planner")
    ollama_up = h.ok or "not installed" in h.reason
    total, avail = _ram()
    seen = conn.execute("SELECT changed_at FROM setting WHERE key='worker.last_seen'").fetchone()
    worker_ok = False
    if seen and seen[0]:
        worker_ok = datetime.fromisoformat(seen[0]) > datetime.now(timezone.utc) - timedelta(seconds=45)
    return {
        "ollama": {"ok": ollama_up, "message": "" if ollama_up else h.reason, "fix": "" if ollama_up else h.fix_command},
        "model": {"ok": h.ok, "name": gw.role("planner")["model"], "message": h.reason, "fix": h.fix_command},
        "planner_hosted": {"ok": hosted.ok, "name": gw.roles[hosted_name]["model"] if hosted_name else None,
                           "message": hosted.reason},
        "edge": {"ok": any(p.exists() for p in EDGE_PATHS)},
        "worker": {"ok": worker_ok, "last_seen": seen[0] if seen else None},
        "disk_free_gb": round(shutil.disk_usage(settings.DATA).free / 2**30, 1),
        "ram_total_gb": total, "ram_available_gb": avail,
        "cloudflare_configured": CloudflareAdapter().configured(),
        "listening": f"{settings.HOST}:{settings.API_PORT}",
    }


@router.get("/usage")
def usage(conn=Depends(get_conn)):
    providers = settings.load_yaml("providers.yaml")
    start = _today_start()
    out = {}
    for name, cfg in providers.items():
        alloc = cfg.get("allocation") or {}
        counts = {o: n for o, n in conn.execute(
            "SELECT outcome, COUNT(*) FROM provider_call WHERE provider=? AND at>=? GROUP BY outcome", (name, start))}
        out[name] = {"label": cfg.get("label", name), "units_today": round(usage_today(conn, name), 1),
                     "allocation": alloc.get("units"), "per": alloc.get("per"),
                     "images_today": counts.get("ok", 0), "cache_hits_today": counts.get("cache_hit", 0),
                     "failures_today": sum(n for o, n in counts.items() if o not in ("ok", "cache_hit"))}
    def calls(provider: str) -> dict:
        n, t_in, t_out, units = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(tokens_in),0), COALESCE(SUM(tokens_out),0), COALESCE(SUM(units_used),0)"
            " FROM provider_call WHERE provider=? AND at>=?", (provider, start)).fetchone()
        return {"calls_today": n, "tokens_in": t_in, "tokens_out": t_out, "units_today": round(units, 1)}

    local, hosted, speech = calls("ollama"), calls("cloudflare_llm"), calls("cloudflare_speech")
    return {"since": start, "resets": "00:00 UTC", "providers": out,
            "planner": {"calls_today": local["calls_today"] + hosted["calls_today"],
                        "tokens_in": local["tokens_in"] + hosted["tokens_in"],
                        "tokens_out": local["tokens_out"] + hosted["tokens_out"],
                        "hosted": hosted, "local": {k: v for k, v in local.items() if k != "units_today"}},
            "speech": {"calls_today": speech["calls_today"], "units_today": speech["units_today"]}}


@router.get("/queue")
def queue_state(conn=Depends(get_conn)):
    counts = [dict(r) for r in conn.execute(
        "SELECT lane, status, COUNT(*) AS n FROM task WHERE status NOT IN ('succeeded','cancelled','failed')"
        " GROUP BY lane, status")]
    running = [dict(r) for r in conn.execute(
        "SELECT id, job_id, type, lane, attempts, worker_id, lease_until, updated_at FROM task"
        " WHERE status IN ('running','cancelling') ORDER BY updated_at")]
    from harness import queue
    return {"lanes": queue.LANE_CAPS, "counts": counts, "running": running}


@router.get("/tools")
def tools(conn=Depends(get_conn)):
    from harness import worker  # noqa: F401  registers the handlers so has_handler is true
    return load(conn).list()


class ToolChange(BaseModel):
    enabled: bool
    adapter: str | None = None


@router.patch("/tools/{name}")
def change_tool(name: str, body: ToolChange, conn=Depends(get_conn)):
    try:
        load(conn).set_enabled(conn, name, body.enabled, adapter=body.adapter, changed_by="console")
    except UnknownTool:
        raise HTTPException(404, "tool or adapter not found")
    except ConfigError as e:
        raise HTTPException(422, {"errors": [{"field": "enabled", "message": str(e)}]})
    return next(t for t in load(conn).list() if t["name"] == name)


@router.get("/models")
def models(conn=Depends(get_conn)):
    from harness.core.gateway import ModelGateway
    cfg = settings.load_yaml("models.yaml").get("roles", {})
    gw = ModelGateway(conn)
    out = {}
    for role, c in cfg.items():
        h = gw.health(role)
        out[role] = {**c, "ready": h.ok, "message": h.reason, "fix": h.fix_command, "digest": h.digest}
    return out


@router.get("/guardrails")
def guardrails(conn=Depends(get_conn)):
    events = [{**dict(r), "evidence": db.loads(r["evidence"])} for r in conn.execute(
        "SELECT id, job_id, task_id, deliverable_id, checkpoint, rule, result, evidence, override_reason, at"
        " FROM guardrail_event ORDER BY at DESC LIMIT 100")]
    return {"rules": settings.load_yaml("guardrails.yaml"), "events": events}


@router.get("/settings/history")
def settings_history(conn=Depends(get_conn)):
    return [{**dict(r), "value": db.loads(r["value"]), "previous": db.loads(r["previous"])} for r in conn.execute(
        "SELECT id, key, value, previous, changed_by, changed_at FROM setting_history ORDER BY id DESC LIMIT 100")]


@router.get("/prompts")
def prompts():
    folder = settings.CONFIG / "prompts"
    out = []
    for p in sorted(folder.glob("*.md")):
        stem = p.stem
        version = stem.rsplit("_v", 1)[-1] if "_v" in stem else ""
        out.append({"name": stem, "version": version, "text": p.read_text(encoding="utf-8")})
    return out
