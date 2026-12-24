"""One brief through the whole pipeline with a fake model, a fake image provider and a fake renderer."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from harness import events, filestore, orchestrator, queue, worker
from harness.core.context import ContextManager
from harness.errors import PermanentError
from harness.models import CampaignBrief
from harness.providers.router import ImageAsset
from harness.tools import plan as plan_tools
from scripts import seed_su_brand
from tests.fakes import CONCEPTS, FakeGateway, copy
from tests.test_image_compose_tool import FakeRenderer
from tests.test_router import NOISY

BRIEF = dict(brand_id="su", product="Undergraduate admission", objective="leads",
             audience="HSC graduates and parents", platforms=["facebook"], language="both",
             message="Spring 2027 admission is open", cta="আজই আবেদন করো")
EN_COPY = copy(headline="Build your future with us", subline="Spring 2027 admission is open",
               cta="Apply today", caption="Your new chapter starts here. Hotline 16701",
               image_prompt="FAILME friends studying in a bright library, no text, no letters, no logos")


class FakeRouter:
    def __init__(self, fail_marker=None):
        self.fail_marker = fail_marker
        self.calls = 0

    def generate(self, req, task_id=None, job_id=None):
        self.calls += 1
        if self.fail_marker and self.fail_marker in req.prompt:
            raise PermanentError("every image provider failed")
        out = req.out_dir / "background.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(NOISY)
        return ImageAsset(path=str(out), width=512, height=512, provider="cloudflare_flux_schnell",
                          model="@cf/flux", seed=req.seed, fallback_note=None)


def make_services(gateway, router):
    def factory(conn):
        return worker.Services(gateway=gateway, context=ContextManager(tokenizer_path=None),
                               renderer=FakeRenderer(), router_factory=lambda conn, snap, guard: router)
    return factory


@pytest.fixture
def su(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    return conn


def start(conn, key="k1"):
    job_id, created = orchestrator.create_job(conn, CampaignBrief(**BRIEF), key)
    assert created
    orchestrator.start_job(conn, job_id)
    return job_id


def deliverables(conn, job_id):
    return {json.loads(r["spec"])["id"]: dict(r) for r in
            conn.execute("SELECT * FROM deliverable WHERE job_id=? ORDER BY id", (job_id,)).fetchall()}


def test_one_brief_to_pending_review(su):
    conn = su
    job_id = start(conn)
    w = worker.Worker(conn, make_services(FakeGateway([CONCEPTS, copy(), EN_COPY]), FakeRouter())(conn))
    w.run_until_idle()
    ds = deliverables(conn, job_id)
    assert set(ds) == {"post1_bn", "post1_en"}
    assert all(d["status"] == "pending_review" for d in ds.values())
    files = [r["path"] for r in conn.execute(
        "SELECT a.path FROM asset a JOIN deliverable d ON d.id=a.deliverable_id WHERE d.job_id=?", (job_id,))]
    assert len(files) == 4 and all(filestore.inside_data(f).exists() for f in files)
    assert orchestrator.job_status(conn, job_id) == "needs_review"
    types = [e["type"] for e in events.since(conn, job_id, 0)]
    assert types[:2] == ["job_created", "task_started"] and types[-1] == "job_completed"
    assert types.count("deliverable_ready") == 2 and types.count("task_succeeded") == 8
    assert types.index("deliverable_ready") > types.index("task_succeeded")


def test_ollama_down_then_up_resumes(su):
    conn = su
    job_id = start(conn)
    gw = FakeGateway([CONCEPTS, copy(), EN_COPY], unavailable=True)
    w = worker.Worker(conn, make_services(gw, FakeRouter())(conn))
    w.run_until_idle()
    job = conn.execute("SELECT needs FROM job WHERE id=?", (job_id,)).fetchone()
    assert "not installed" in job["needs"]
    waiting = [e for e in events.since(conn, job_id, 0) if e["type"] == "task_waiting"]
    assert waiting and waiting[0]["data"]["fix_command"] == "ollama pull qwen3:4b"
    assert orchestrator.job_status(conn, job_id) == "running"
    t = conn.execute("SELECT attempts, status FROM task WHERE type='plan.concepts'").fetchone()
    assert t["status"] == "queued" and t["attempts"] == 0  # waiting does not use an attempt

    gw.unavailable = False
    w.clock = lambda: datetime.now(timezone.utc) + timedelta(seconds=31)
    w.run_until_idle()
    assert orchestrator.job_status(conn, job_id) == "needs_review"
    assert conn.execute("SELECT needs FROM job WHERE id=?", (job_id,)).fetchone()["needs"] is None


def test_cancel_mid_job(su):
    conn = su
    job_id = start(conn)
    w = worker.Worker(conn, make_services(FakeGateway([CONCEPTS, copy(), EN_COPY]), FakeRouter())(conn))
    w.run_until_idle(max_steps=2)  # the plan is done, the image tasks are queued
    orchestrator.cancel(conn, job_id)
    started_before = sum(e["type"] == "task_started" for e in events.since(conn, job_id, 0))
    w.run_until_idle()
    started_after = sum(e["type"] == "task_started" for e in events.since(conn, job_id, 0))
    assert started_after == started_before
    assert orchestrator.job_status(conn, job_id) == "cancelled"
    left = conn.execute("SELECT COUNT(*) FROM task WHERE job_id=? AND status NOT IN ('succeeded','cancelled')",
                        (job_id,)).fetchone()[0]
    assert left == 0
    assert all(d["status"] == "cancelled" for d in deliverables(conn, job_id).values())


def test_failed_image_does_not_block_other_deliverable(su):
    conn = su
    job_id = start(conn)
    w = worker.Worker(conn, make_services(FakeGateway([CONCEPTS, copy(), EN_COPY]), FakeRouter("FAILME"))(conn))
    w.run_until_idle()
    ds = deliverables(conn, job_id)
    assert ds["post1_bn"]["status"] == "pending_review"
    assert ds["post1_en"]["status"] == "failed"
    assert "every image provider failed" in json.loads(ds["post1_en"]["flags"])[0]["evidence"]
    assert orchestrator.job_status(conn, job_id) == "partially_failed"


def test_qc_regeneration_adds_a_new_chain(su):
    conn = su
    job_id = start(conn)
    w = worker.Worker(conn, make_services(FakeGateway([CONCEPTS, copy(), EN_COPY]), FakeRouter())(conn))
    w.run_until_idle(max_steps=2)
    did = next(iter(deliverables(conn, job_id).values()))["id"]
    before = conn.execute("SELECT COUNT(*) FROM task WHERE deliverable_id=?", (did,)).fetchone()[0]
    orchestrator.add_chain(conn, job_id, did)
    after = conn.execute("SELECT COUNT(*) FROM task WHERE deliverable_id=?", (did,)).fetchone()[0]
    assert after == before + 3
    w.run_until_idle()
    assert orchestrator.job_status(conn, job_id) == "needs_review"


def test_rerun_of_plan_keeps_one_deliverable_per_post(su):
    conn = su
    job_id = start(conn)
    brief = CampaignBrief(**BRIEF)
    plan = plan_tools.build_fallback_plan(brief, plan_tools.skeletons(brief))
    first = plan_tools.save_plan(conn, job_id, plan)
    second = plan_tools.save_plan(conn, job_id, plan)  # the worker died after saving and the task ran again
    assert first["deliverable_ids"] == second["deliverable_ids"]
    assert conn.execute("SELECT COUNT(*) FROM deliverable WHERE job_id=?", (job_id,)).fetchone()[0] == 2
    orchestrator.expand(conn, job_id, second)
    orchestrator.expand(conn, job_id, second)
    assert conn.execute("SELECT COUNT(*) FROM task WHERE job_id=? AND type='image.background'",
                        (job_id,)).fetchone()[0] == 2


def test_same_idempotency_key_returns_same_job(su):
    conn = su
    a, created_a = orchestrator.create_job(conn, CampaignBrief(**BRIEF), "same")
    b, created_b = orchestrator.create_job(conn, CampaignBrief(**BRIEF), "same")
    assert a == b and created_a and not created_b


def test_step_limit_stops_a_runaway_job(su):
    conn = su
    job_id = start(conn)
    conn.execute("UPDATE job SET steps_used=100 WHERE id=?", (job_id,))
    w = worker.Worker(conn, make_services(FakeGateway([CONCEPTS]), FakeRouter())(conn))
    w.run_until_idle()
    t = conn.execute("SELECT status, error_kind FROM task WHERE type='plan.concepts'").fetchone()
    assert t["status"] == "failed" and t["error_kind"] == "step_limit"
    assert orchestrator.job_status(conn, job_id) == "failed"


def test_worker_refuses_invalid_tool_config(su, capsys, monkeypatch):
    from harness.core.registry import load
    load(su).set_enabled(su, "image.compose", False, changed_by="test")
    monkeypatch.setattr(worker.db, "connect", lambda: su)
    monkeypatch.setattr(worker, "serve", lambda *a, **k: pytest.fail("serve must not start"))
    assert worker.main() == 2
    assert "image.compose" in capsys.readouterr().err
