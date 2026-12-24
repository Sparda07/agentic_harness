import hashlib
import json

import pytest
from PIL import Image

from harness import filestore
from harness.brand import context_builder, profile
from harness.core.registry import TaskContext, load
from harness.models import CampaignBrief
from harness.render import templates
from harness.render.renderer import LayoutReport
from harness.tools import image as image_tools
from scripts import seed_su_brand
from tests.fakes import copy
from tests.helpers import make_job
from tests.test_router import NOISY


class FakeRenderer:
    """Writes a PNG of the requested size and reports a layout; records what it was asked to draw."""

    def __init__(self, overflow=False):
        self.calls = []
        self.overflow = overflow

    def render(self, template_id, slots, render_pack, size, out, background_path):
        self.calls.append({"template_id": template_id, "slots": slots, "size": size, "out": out,
                           "background": background_path})
        with Image.open(background_path) as bg:  # cropped to the design's picture area at each size, never stretched
            assert bg.size == templates.picture_box(template_id, *size)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, (40, 50, 120)).save(out)
        return LayoutReport(overflow=self.overflow, font_sizes={"headline": 78}, min_sizes={"headline": 40},
                            logo_box=[64, 64, 500, 90], text_boxes={"headline": [64, 900, 952, 95]})


@pytest.fixture
def setup(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    make_job(conn, brand_id="su")
    brief = CampaignBrief(brand_id="su", product="Admission", objective="leads", audience="HSC graduates",
                          platforms=["facebook", "linkedin"], language="bn", message="ভর্তি চলছে", cta="আবেদন করো")
    snap = context_builder.build_packs(profile.get(conn, "su"), brief, [])
    spec = {**copy(), "id": "post1_bn", "platform": "facebook", "platforms": ["facebook", "linkedin"],
            "size": "1080x1350", "language": "bn", "visual_source": "ai_scene"}
    bg_path = filestore.task_dir("j1", "t0") / "background.png"
    bg_path.parent.mkdir(parents=True, exist_ok=True)
    bg_path.write_bytes(NOISY)
    conn.execute("INSERT INTO deliverable(id, job_id, kind, status, spec, background) "
                 "VALUES ('d1','j1','image','generating',?,?)",
                 (json.dumps(spec), json.dumps({"path": str(bg_path), "provider": "cloudflare_flux_schnell"})))
    conn.execute("INSERT INTO task(id, job_id, type, lane, status) VALUES ('t1','j1','image.compose','light','running')")
    renderer = FakeRenderer()
    ctx = TaskContext(conn=conn, job_id="j1", task_id="t1", deliverable_id="d1", brand_snapshot=snap,
                      task_dir=filestore.task_dir("j1", "t1"), spec=load(conn).get("image.compose"),
                      extra={"renderer": renderer})
    return ctx, renderer, spec


def test_renders_every_export_size(setup):
    ctx, renderer, _ = setup
    out = image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert [c["size"] for c in renderer.calls] == [(1080, 1350), (1080, 1080), (1200, 1200)]
    names = sorted(p.split("\\")[-1].split("/")[-1] for p in out["files"])
    assert names == ["facebook_1080x1080.png", "facebook_1080x1350.png", "linkedin_1200x1200.png"]
    folder = filestore.deliverable_dir("j1", "d1")
    assert all(str(folder) in p for p in out["files"])


def test_slots_are_the_planned_copy(setup):
    ctx, renderer, spec = setup
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    slots = renderer.calls[0]["slots"]
    assert slots["headline"] == spec["headline"] and slots["subline"] == spec["subline"] and slots["cta"] == spec["cta"]
    assert "caption" not in slots  # the caption goes with the post, not on the picture
    assert renderer.calls[0]["template_id"] == "post_classic"


def test_assets_recorded_with_sha256(setup, conn):
    ctx, _, _ = setup
    out = image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    rows = conn.execute("SELECT * FROM asset WHERE deliverable_id='d1' ORDER BY width, height").fetchall()
    assert len(rows) == 3
    for r in rows:
        data = open(r["path"], "rb").read()
        assert r["sha256"] == hashlib.sha256(data).hexdigest() and r["mime"] == "image/png"
    assert {r["platform"] for r in rows} == {"facebook", "linkedin"}
    assert set(out["layout"]) == {"1080x1350", "1080x1080", "1200x1200"}


def test_rerun_replaces_assets(setup, conn):
    ctx, _, _ = setup
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert conn.execute("SELECT COUNT(*) FROM asset WHERE deliverable_id='d1'").fetchone()[0] == 3


def test_layout_stored_with_overflow(setup, conn):
    ctx, renderer, _ = setup
    renderer.overflow = True
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    layout = json.loads(conn.execute("SELECT layout FROM deliverable WHERE id='d1'").fetchone()[0])
    assert layout["1080x1350"]["overflow"] is True
    assert layout["1080x1350"]["logo_box"] == [64, 64, 500, 90]


def test_missing_background_is_an_error(setup, conn):
    ctx, _, _ = setup
    conn.execute("UPDATE deliverable SET background=NULL WHERE id='d1'")
    with pytest.raises(RuntimeError, match="background"):
        image_tools.image_compose(ctx, {"deliverable_id": "d1"})


def _respec(conn, spec, **changes):
    conn.execute("UPDATE deliverable SET spec=? WHERE id='d1'", (json.dumps({**spec, **changes}),))


def test_the_post_uses_the_design_its_spec_names(setup, conn):
    ctx, renderer, spec = setup
    _respec(conn, spec, template_id="post_split")
    out = image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert {c["template_id"] for c in renderer.calls} == {"post_split"} and out["template_id"] == "post_split"
    with Image.open(renderer.calls[0]["background"]) as bg:
        assert bg.size == (1080, 756)  # split: the picture fills the top part only


def test_an_unknown_design_falls_back_to_classic(setup, conn):
    ctx, renderer, spec = setup
    _respec(conn, spec, template_id="nope")
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert {c["template_id"] for c in renderer.calls} == {"post_classic"}


def test_story_adds_a_tall_size_with_a_square_picture(setup, conn):
    ctx, renderer, spec = setup
    _respec(conn, spec, story=True)
    out = image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert renderer.calls[-1]["size"] == (1080, 1920)
    assert any(p.replace("\\", "/").endswith("/story_1080x1920.png") for p in out["files"])
    with Image.open(renderer.calls[-1]["background"]) as bg:
        assert bg.size == (1080, 1080)


@pytest.mark.parametrize("language, badge", [("bn", "২/৩"), ("en", "2/3")])
def test_a_carousel_slide_shows_its_number(setup, conn, language, badge):
    ctx, renderer, spec = setup
    _respec(conn, spec, slide=2, slides=3, language=language)
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert renderer.calls[0]["slots"]["badge"] == badge


def test_a_single_post_has_no_badge(setup):
    ctx, renderer, _ = setup
    image_tools.image_compose(ctx, {"deliverable_id": "d1"})
    assert renderer.calls[0]["slots"].get("badge", "") == ""
