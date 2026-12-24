"""Orchestrator: turns a brief into a job and a recipe into a task graph, and derives the job's status.

image_post recipe:  plan.concepts -> plan.details -> per deliverable: image.background -> image.compose -> qc.image
"""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3

from harness import db, events, queue, settings
from harness.brand import profile as brand_profile
from harness.brand.context_builder import build_packs
from harness.core.guardrails import Guardrails
from harness.core.registry import load, load_recipe
from harness.models import CampaignBrief, ImageDeliverableSpec
from harness.render import templates
from harness.tools.plan import deliverable_id as make_deliverable_id, skeletons

RECIPE = "image_post"
ACTIVE = ("waiting", "queued", "running", "retry_wait", "cancelling")
MAX_VARIANTS = 6  # alternatives per post: each one is a new picture, and pictures use the free allocation


class TooManyVariants(Exception):
    pass


class InputRejected(Exception):
    def __init__(self, problems: list[dict]):
        super().__init__("; ".join(p.get("message", p.get("rule", "")) for p in problems))
        self.problems = problems


def settings_version() -> str:
    h = hashlib.sha256()
    for name in ("tools.yaml", "guardrails.yaml", "models.yaml", "providers.yaml", "platform_limits.yaml"):
        path = settings.CONFIG / name
        if path.exists():
            h.update(path.read_bytes())
    return h.hexdigest()[:12]


class DuplicateJob(Exception):
    """The same brief is already queued or running."""
    def __init__(self, job_id: str):
        super().__init__(f"the same brief is already running as job {job_id}")
        self.job_id = job_id


def _snapshot(conn: sqlite3.Connection, brief: CampaignBrief) -> tuple[dict, int]:
    prof = brand_profile.get(conn, brief.brand_id)
    if prof is None:
        raise InputRejected([{"rule": "brand_exists", "field": "brand_id",
                              "message": f"Brand '{brief.brand_id}' does not exist"}])
    notes = [dict(r) for r in conn.execute(
        "SELECT language, platform, kind, text FROM feedback_note WHERE brand_id=? AND active=1 ORDER BY created_at DESC",
        (brief.brand_id,)).fetchall()]
    return build_packs(prof, brief, notes), prof.profile_version


def create_campaign(conn: sqlite3.Connection, brief: CampaignBrief) -> str:
    """Checkpoint 1: the brief and the brand must be usable before a campaign is stored."""
    snapshot, _ = _snapshot(conn, brief)
    results = Guardrails(conn, snapshot).check_input(brief)
    blocked = [{"rule": r.rule, **r.evidence} for r in results if r.outcome == "block"]
    if blocked:
        raise InputRejected(blocked)
    campaign_id = db.new_id("c_")
    conn.execute("INSERT INTO campaign(id, brand_id, brief, language, platform, created_at) VALUES (?,?,?,?,?,?)",
                 (campaign_id, brief.brand_id, brief.model_dump_json(), brief.language, ",".join(brief.platforms),
                  db.now()))
    return campaign_id


def campaign_brief(conn: sqlite3.Connection, campaign_id: str) -> CampaignBrief:
    r = conn.execute("SELECT brief FROM campaign WHERE id=?", (campaign_id,)).fetchone()
    if r is None:
        raise KeyError(campaign_id)
    return CampaignBrief.model_validate_json(r["brief"])


def create_job_for(conn: sqlite3.Connection, campaign_id: str, idempotency_key: str,
                   force: bool = False) -> tuple[str, bool]:
    """Returns (job_id, created). The same key returns the existing job (a double click makes one job).
    The same brief while a job for it is queued or running raises DuplicateJob unless force is set."""
    found = conn.execute("SELECT id FROM job WHERE idempotency_key=?", (idempotency_key,)).fetchone()
    if found:
        return found["id"], False
    brief = campaign_brief(conn, campaign_id)
    snapshot, version = _snapshot(conn, brief)
    fingerprint = hashlib.sha256(f"{brief.model_dump_json()}|{version}".encode()).hexdigest()[:16]
    if not force:
        busy = conn.execute("SELECT id FROM job WHERE fingerprint=? AND status IN ('queued','running')"
                            " ORDER BY created_at DESC LIMIT 1", (fingerprint,)).fetchone()
        if busy:
            raise DuplicateJob(busy["id"])
    job_id, stamp = db.new_id("j_"), db.now()
    try:
        conn.execute("INSERT INTO job(id, campaign_id, idempotency_key, fingerprint, brand_snapshot, settings_version,"
                     " status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (job_id, campaign_id, idempotency_key, fingerprint, db.dumps(snapshot), settings_version(),
                      "queued", stamp, stamp))
    except sqlite3.IntegrityError:  # another request with the same key won the race
        return conn.execute("SELECT id FROM job WHERE idempotency_key=?", (idempotency_key,)).fetchone()["id"], False
    events.emit(conn, job_id, "job_created", {"brand_id": brief.brand_id, "campaign_id": campaign_id})
    return job_id, True


def create_job(conn: sqlite3.Connection, brief: CampaignBrief, idempotency_key: str) -> tuple[str, bool]:
    found = conn.execute("SELECT id FROM job WHERE idempotency_key=?", (idempotency_key,)).fetchone()
    if found:
        return found["id"], False
    return create_job_for(conn, create_campaign(conn, brief), idempotency_key, force=True)


def brief_for(conn: sqlite3.Connection, job_id: str) -> CampaignBrief:
    r = conn.execute("SELECT c.brief FROM job j JOIN campaign c ON c.id=j.campaign_id WHERE j.id=?", (job_id,)).fetchone()
    return CampaignBrief.model_validate_json(r["brief"])


def start_job(conn: sqlite3.Connection, job_id: str) -> list[str]:
    registry = load(conn)
    recipe = load_recipe(RECIPE)
    registry.validate_recipe(recipe["plan"] + recipe["per_deliverable"])
    if conn.execute("SELECT 1 FROM task WHERE job_id=? AND type=?", (job_id, recipe["plan"][0])).fetchone():
        return []  # already started
    brief = brief_for(conn, job_id)
    payload = {"brief": brief.model_dump(), "skeletons": skeletons(brief)}
    ids, prev = [], None
    for step in recipe["plan"]:
        prev = queue.add_task(conn, job_id, step, registry.get(step).lane, payload, depends_on=[prev] if prev else None)
        ids.append(prev)
    conn.execute("UPDATE job SET status='running', updated_at=? WHERE id=?", (db.now(), job_id))
    return ids


def _add_steps(conn, job_id: str, deliverable_id: str, steps: list[str], first_input: dict | None = None) -> list[str]:
    registry = load(conn)
    ids, prev = [], None
    for i, step in enumerate(steps):
        payload = {"deliverable_id": deliverable_id, **((first_input or {}) if i == 0 else {})}
        prev = queue.add_task(conn, job_id, step, registry.get(step).lane, payload,
                              depends_on=[prev] if prev else None, deliverable_id=deliverable_id)
        ids.append(prev)
    conn.execute("UPDATE deliverable SET status='generating', updated_at=? WHERE id=?", (db.now(), deliverable_id))
    conn.execute("UPDATE job SET status='running', updated_at=? WHERE id=?", (db.now(), job_id))
    return ids


def add_chain(conn: sqlite3.Connection, job_id: str, deliverable_id: str, seed: int | None = None) -> list[str]:
    """Adds image.background -> image.compose -> qc.image for one deliverable (also used to regenerate)."""
    return _add_steps(conn, job_id, deliverable_id, load_recipe(RECIPE)["per_deliverable"],
                      {"seed": seed} if seed else None)


def add_rerender(conn: sqlite3.Connection, job_id: str, deliverable_id: str) -> list[str]:
    """After a text edit: render and check again, keep the picture."""
    steps = load_recipe(RECIPE)["per_deliverable"]
    return _add_steps(conn, job_id, deliverable_id, steps[1:])


def _spec_of(conn, did: str) -> ImageDeliverableSpec:
    return ImageDeliverableSpec.model_validate_json(
        conn.execute("SELECT spec FROM deliverable WHERE id=?", (did,)).fetchone()["spec"])


def option_group(conn: sqlite3.Connection, deliverable_id: str) -> tuple[str, list[str]]:
    """The first post and every alternative made of it: (first post's id, [its alternatives' ids])."""
    row = conn.execute("SELECT job_id, spec FROM deliverable WHERE id=?", (deliverable_id,)).fetchone()
    root = ImageDeliverableSpec.model_validate_json(row["spec"]).variant_of or deliverable_id
    others = [r["id"] for r in conn.execute("SELECT id, spec FROM deliverable WHERE job_id=? ORDER BY created_at, id",
                                            (row["job_id"],))
              if json.loads(r["spec"]).get("variant_of") == root]
    return root, others


def add_variants(conn: sqlite3.Connection, job_id: str, deliverable_id: str, count: int = 2) -> list[str]:
    """New alternatives of a post: the same words in the other designs, each on a new picture."""
    from harness.tools.image import design_for

    spec = _spec_of(conn, deliverable_id)
    root, taken = option_group(conn, deliverable_id)
    if len(taken) + count > MAX_VARIANTS:
        raise TooManyVariants(f"This post already has {len(taken)} alternatives")
    root_spec = _spec_of(conn, root)
    job = conn.execute("SELECT brand_snapshot FROM job WHERE id=?", (job_id,)).fetchone()
    pack = (db.loads(job["brand_snapshot"]) or {}).get("render_pack", {})
    current = design_for(spec, pack)
    designs = [t for t in templates.available() if t != current] or [current]
    stamp, ids = db.now(), []
    for i in range(count):
        n = len(taken) + i + 1
        alt = spec.model_copy(update={"id": f"{root_spec.id}-v{n}", "variant_of": root,
                                      "template_id": designs[(len(taken) + i) % len(designs)]})
        did = make_deliverable_id(job_id, alt.id)
        conn.execute("INSERT INTO deliverable(id, job_id, kind, status, spec, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?)", (did, job_id, "image", "generating", alt.model_dump_json(), stamp, stamp))
        add_chain(conn, job_id, did, seed=random.randint(1, 2**31 - 1))
        ids.append(did)
    events.emit(conn, job_id, "deliverables_added", {"deliverable_ids": ids, "variant_of": root})
    return ids


def has_live_tasks(conn: sqlite3.Connection, deliverable_id: str) -> bool:
    marks = ",".join("?" * len(ACTIVE))
    return conn.execute(f"SELECT 1 FROM task WHERE deliverable_id=? AND status IN ({marks})",
                        (deliverable_id, *ACTIVE)).fetchone() is not None


def expand(conn: sqlite3.Connection, job_id: str, plan_output: dict, force: bool = False) -> None:
    first = load_recipe(RECIPE)["per_deliverable"][0]
    for did in plan_output.get("deliverable_ids", []):
        live = conn.execute("SELECT 1 FROM task WHERE deliverable_id=? AND type=? AND status NOT IN ('failed','cancelled')",
                            (did, first)).fetchone()
        if force and has_live_tasks(conn, did):
            continue
        if force or not live:
            add_chain(conn, job_id, did)


def cancel(conn: sqlite3.Connection, job_id: str) -> None:
    queue.cancel_job(conn, job_id)
    conn.execute("UPDATE deliverable SET status='cancelled', updated_at=? WHERE job_id=? AND status='generating'",
                 (db.now(), job_id))
    events.emit(conn, job_id, "job_cancelling", {})
    refresh(conn, job_id)


def job_status(conn: sqlite3.Connection, job_id: str) -> str:
    job = conn.execute("SELECT cancel_requested FROM job WHERE id=?", (job_id,)).fetchone()
    tasks = [r["status"] for r in conn.execute("SELECT status FROM task WHERE job_id=?", (job_id,))]
    if any(s in ACTIVE for s in tasks):
        return "cancelling" if job["cancel_requested"] else "running"
    if job["cancel_requested"]:
        return "cancelled"
    ds = [r["status"] for r in conn.execute("SELECT status FROM deliverable WHERE job_id=?", (job_id,))]
    if not ds:
        return "failed" if tasks else "queued"
    done = [s for s in ds if s in ("pending_review", "editing", "approved", "rejected")]
    failed = [s for s in ds if s == "failed"]
    if not done:
        return "failed"
    if failed:
        return "partially_failed"
    if all(s in ("approved", "rejected") for s in ds):
        return "completed"
    return "needs_review"


def refresh(conn: sqlite3.Connection, job_id: str) -> str:
    """Stores the derived status; emits job_completed once when no task is left to run."""
    old = conn.execute("SELECT status FROM job WHERE id=?", (job_id,)).fetchone()["status"]
    new = job_status(conn, job_id)
    if new != old:
        conn.execute("UPDATE job SET status=?, updated_at=? WHERE id=?", (new, db.now(), job_id))
        if new in ("needs_review", "completed", "partially_failed", "failed", "cancelled") and \
                old in ("running", "queued", "cancelling"):
            events.emit(conn, job_id, "job_completed", {"status": new})
    return new


def fail_deliverable(conn: sqlite3.Connection, deliverable_id: str, reason: str) -> None:
    flags = [{"check": "generation", "size": None, "action": "regenerate", "evidence": reason}]
    conn.execute("UPDATE deliverable SET status='failed', flags=?, updated_at=? WHERE id=? AND status='generating'",
                 (json.dumps(flags, ensure_ascii=False), db.now(), deliverable_id))
