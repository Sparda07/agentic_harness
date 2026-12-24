import json

import pytest

from harness import db, filestore
from harness.brand import context_builder, profile
from harness.core.guardrails import Guardrails
from harness.core.registry import TaskContext, load
from harness.models import CampaignBrief
from harness.providers.router import ImageAsset
from harness.tools import image as image_tools
from scripts import seed_su_brand
from tests.fakes import copy
from tests.helpers import make_job


class FakeRouter:
    def __init__(self):
        self.requests = []

    def generate(self, req, task_id=None, job_id=None):
        self.requests.append(req)
        out = req.out_dir / "background.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"png")
        return ImageAsset(path=str(out), width=1024, height=1024, provider="cloudflare_flux_schnell",
                          model="@cf/flux", seed=req.seed, fallback_note=None)


@pytest.fixture
def setup(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    make_job(conn, brand_id="su")
    brief = CampaignBrief(brand_id="su", product="Admission", objective="leads", audience="HSC graduates",
                          platforms=["facebook"], language="bn", message="ভর্তি চলছে", cta="আবেদন করো")
    snap = context_builder.build_packs(profile.get(conn, "su"), brief, [])
    spec = {**copy(image_prompt="Sonargaon University students on campus, call 01933669966, price 5000 tk"),
            "id": "post1_bn", "platform": "facebook", "platforms": ["facebook"], "size": "1080x1350",
            "language": "bn", "visual_source": "ai_scene"}
    conn.execute("INSERT INTO deliverable(id, job_id, kind, status, spec) VALUES ('d1','j1','image','generating',?)",
                 (json.dumps(spec),))
    conn.execute("INSERT INTO task(id, job_id, type, lane, status) VALUES ('t1','j1','image.background','net','running')")
    router = FakeRouter()
    ctx = TaskContext(conn=conn, job_id="j1", task_id="t1", deliverable_id="d1", brand_snapshot=snap,
                      task_dir=filestore.task_dir("j1", "t1"), spec=load(conn).get("image.background"),
                      extra={"router": router, "guardrails": Guardrails(conn, snap)})
    return ctx, router


def test_prompt_built_and_cleaned(setup):
    ctx, router = setup
    image_tools.image_background(ctx, {"deliverable_id": "d1"})
    prompt = router.requests[0].prompt
    assert "Sonargaon" not in prompt and "01933669966" not in prompt and "5000 tk" not in prompt
    assert "Bangladeshi" in prompt
    assert prompt.endswith("photographic, high detail, no text, no letters, no logos")
    assert "watermark" in router.requests[0].negative_prompt


def test_background_recorded_on_deliverable(setup, conn):
    ctx, _ = setup
    out = image_tools.image_background(ctx, {"deliverable_id": "d1"})
    bg = json.loads(conn.execute("SELECT background FROM deliverable WHERE id='d1'").fetchone()[0])
    assert bg["provider"] == "cloudflare_flux_schnell" and out["path"].endswith("background.png")


def test_regen_count_changes_seed(setup, conn):
    ctx, router = setup
    image_tools.image_background(ctx, {"deliverable_id": "d1"})
    conn.execute("UPDATE deliverable SET regen_count=1 WHERE id='d1'")
    image_tools.image_background(ctx, {"deliverable_id": "d1"})
    assert router.requests[0].seed != router.requests[1].seed


def test_template_only_skips_ai(setup, conn):
    ctx, router = setup
    spec = json.loads(conn.execute("SELECT spec FROM deliverable WHERE id='d1'").fetchone()[0])
    spec["visual_source"] = "template_only"
    conn.execute("UPDATE deliverable SET spec=? WHERE id='d1'", (json.dumps(spec),))
    image_tools.image_background(ctx, {"deliverable_id": "d1"})
    assert router.requests[0].template_only is True
