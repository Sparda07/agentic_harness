import hashlib
import json

import pytest
from PIL import Image, ImageDraw

from harness import filestore
from harness.brand import context_builder, profile
from harness.core.registry import TaskContext, load
from harness.imaging.processor import crop_to
from harness.models import CampaignBrief
from harness.render import templates
from harness.tools import qc
from scripts import seed_su_brand
from tests.fakes import copy
from tests.helpers import make_job
from tests.test_router import NOISY

SIZES = [("facebook", 1080, 1350), ("facebook", 1080, 1080)]
LOGO_BOX = [64, 64, 500, 90]


def write_finals(conn, bg_path, tmp, *, palette=True, overflow=False, logo=True, design="post_classic"):
    """Simulates image.compose: final files, ASSET rows and the layout report."""
    layout = {}
    conn.execute("DELETE FROM asset WHERE deliverable_id='d1'")
    for platform, w, h in SIZES:
        pw, ph = templates.picture_box(design, w, h)
        crop = crop_to(bg_path, pw, ph, tmp / f"crop_{w}x{h}.png")
        final = Image.new("RGB", (w, h), "#2B3175")
        with Image.open(crop) as im:
            final.paste(im.convert("RGB"), (0, 0))
        draw = ImageDraw.Draw(final)
        if palette:
            draw.rectangle([0, int(h * 0.6), w, h], fill="#2B3175")  # the brand gradient area
        else:
            draw.rectangle([0, int(h * 0.6), w, h], fill="#00C853")
        if logo:
            x, y, bw, bh = LOGO_BOX
            draw.rectangle([x, y, x + bw, y + bh], fill="white")
        out = filestore.deliverable_dir("j1", "d1") / f"{platform}_{w}x{h}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        final.save(out)
        conn.execute("INSERT INTO asset(id, deliverable_id, path, mime, width, height, sha256, platform) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     (f"a{w}{h}", "d1", str(out), "image/png", w, h,
                      hashlib.sha256(out.read_bytes()).hexdigest(), platform))
        layout[f"{w}x{h}"] = {"overflow": overflow, "font_sizes": {"headline": 40 if overflow else 78},
                              "min_sizes": {"headline": 40}, "logo_box": LOGO_BOX,
                              "text_boxes": {"headline": [64, 900, 952, 95]}, "fonts_ok": True}
    conn.execute("UPDATE deliverable SET layout=? WHERE id='d1'", (json.dumps(layout),))


class Regen:
    def __init__(self):
        self.calls = []

    def __call__(self, deliverable_id):
        self.calls.append(deliverable_id)


@pytest.fixture
def setup(conn, isolated):
    seed_su_brand.seed(conn, download_fonts=False)
    make_job(conn, brand_id="su")
    brief = CampaignBrief(brand_id="su", product="Admission", objective="leads", audience="HSC graduates",
                          platforms=["facebook"], language="bn", message="ভর্তি চলছে", cta="আবেদন করো")
    snap = context_builder.build_packs(profile.get(conn, "su"), brief, [])
    spec = {**copy(), "id": "post1_bn", "platform": "facebook", "platforms": ["facebook"], "size": "1080x1350",
            "language": "bn", "visual_source": "ai_scene"}
    bg = isolated / "jobs" / "j1" / "tasks" / "t0" / "background.png"
    bg.parent.mkdir(parents=True, exist_ok=True)
    bg.write_bytes(NOISY)
    conn.execute("INSERT INTO deliverable(id, job_id, kind, status, spec, background) "
                 "VALUES ('d1','j1','image','generating',?,?)",
                 (json.dumps(spec), json.dumps({"path": str(bg), "provider": "cloudflare_flux_schnell"})))
    conn.execute("INSERT INTO task(id, job_id, type, lane, status) VALUES ('t1','j1','qc.image','light','running')")
    regen = Regen()
    events = []
    ctx = TaskContext(conn=conn, job_id="j1", task_id="t1", deliverable_id="d1", brand_snapshot=snap,
                      task_dir=filestore.task_dir("j1", "t1"), spec=load(conn).get("qc.image"),
                      emit=lambda t, d: events.append((t, d)), extra={"regenerate": regen})
    tmp = isolated / "tmp"
    tmp.mkdir()
    return ctx, regen, bg, tmp, events


def status(conn):
    r = conn.execute("SELECT status, flags, regen_count, qc_report FROM deliverable WHERE id='d1'").fetchone()
    return r["status"], json.loads(r["flags"]), r["regen_count"], json.loads(r["qc_report"] or "null")


def test_all_pass_goes_to_review(setup, conn):
    ctx, regen, bg, tmp, events = setup
    write_finals(conn, bg, tmp)
    report = qc.qc_image(ctx, {"deliverable_id": "d1"})
    st, flags, _, stored = status(conn)
    assert st == "pending_review" and flags == [] and regen.calls == []
    assert all(c["passed"] is not False for c in report["checks"])
    assert any(c["name"] == "picture_quality" and c["severity"] == "human" for c in report["checks"])
    assert stored["checks"] == report["checks"]
    assert (ctx.task_dir / "qc_report.json").exists()
    assert ("deliverable_ready", {"deliverable_id": "d1", "status": "pending_review", "flagged": False}) in events


def test_overflow_flags_for_edit(setup, conn):
    ctx, regen, bg, tmp, _ = setup
    write_finals(conn, bg, tmp, overflow=True)
    qc.qc_image(ctx, {"deliverable_id": "d1"})
    st, flags, _, _ = status(conn)
    assert st == "pending_review" and regen.calls == []
    assert {"check": "text_fits", "action": "edit"}.items() <= flags[0].items()


def test_blank_picture_regenerates_then_flags(setup, conn):
    ctx, regen, bg, tmp, _ = setup
    write_finals(conn, bg, tmp)
    Image.new("RGB", (1024, 1024), (128, 128, 128)).save(bg, "PNG")  # the picture came back flat
    qc.qc_image(ctx, {"deliverable_id": "d1"})
    assert status(conn)[0] == "generating" and status(conn)[2] == 1 and regen.calls == ["d1"]
    qc.qc_image(ctx, {"deliverable_id": "d1"})
    assert status(conn)[2] == 2 and len(regen.calls) == 2
    qc.qc_image(ctx, {"deliverable_id": "d1"})  # third failure: attempts used up
    st, flags, count, _ = status(conn)
    assert st == "pending_review" and count == 2 and len(regen.calls) == 2
    assert flags[0]["check"] == "picture_not_blank" and flags[0]["action"] == "regenerate"


def test_palette_mismatch_is_warning_only(setup, conn):
    ctx, regen, bg, tmp, _ = setup
    write_finals(conn, bg, tmp, palette=False)
    report = qc.qc_image(ctx, {"deliverable_id": "d1"})
    st, flags, _, _ = status(conn)
    palette = [c for c in report["checks"] if c["name"] == "brand_palette"]
    assert palette and all(c["severity"] == "warning" for c in palette)
    assert any(c["passed"] is False for c in palette)
    assert st == "pending_review" and flags == []


def test_banned_word_in_text_blocks(setup, conn):
    ctx, regen, bg, tmp, _ = setup
    spec = json.loads(conn.execute("SELECT spec FROM deliverable WHERE id='d1'").fetchone()[0])
    spec["subline"] = "স্প্রিং সেশনে বিশেষ ডিসকাউন্ট"
    conn.execute("UPDATE deliverable SET spec=? WHERE id='d1'", (json.dumps(spec),))
    write_finals(conn, bg, tmp)
    qc.qc_image(ctx, {"deliverable_id": "d1"})
    st, flags, _, _ = status(conn)
    assert st == "pending_review" and regen.calls == []
    banned = [f for f in flags if f["check"] == "banned_words"]
    assert banned and "ডিসকাউন্ট" in banned[0]["evidence"] and banned[0]["action"] == "edit"


def test_missing_logo_blocks(setup, conn):
    ctx, regen, bg, tmp, _ = setup
    write_finals(conn, bg, tmp, logo=False)
    qc.qc_image(ctx, {"deliverable_id": "d1"})
    st, flags, _, _ = status(conn)
    assert st == "pending_review" and any(f["check"] == "logo_present" for f in flags)


def test_wrong_size_blocks(setup, conn):
    ctx, regen, bg, tmp, _ = setup
    write_finals(conn, bg, tmp)
    path = conn.execute("SELECT path FROM asset WHERE width=1080 AND height=1080").fetchone()[0]
    with Image.open(path) as im:
        im.resize((1000, 1000)).save(path)
    qc.qc_image(ctx, {"deliverable_id": "d1"})
    flags = status(conn)[1]
    assert any(f["check"] == "exact_size" and f["size"] == "1080x1080" for f in flags)


def test_logo_check_not_needed_for_a_brand_without_mark():
    from harness.tools.qc import _logo_check
    check = _logo_check(None, None, [0, 0, 0, 0], "1080x1350", has_mark=False)
    assert check.passed is True and check.severity == "info"


def test_missing_logo_blocks_on_a_split_design(setup, conn):
    """The logo check compares against the picture as the design placed it (split: the top part only)."""
    ctx, _, bg, tmp, _ = setup
    spec = json.loads(conn.execute("SELECT spec FROM deliverable WHERE id='d1'").fetchone()[0])
    conn.execute("UPDATE deliverable SET spec=? WHERE id='d1'", (json.dumps({**spec, "template_id": "post_split"}),))
    write_finals(conn, bg, tmp, logo=False, design="post_split")
    report = qc.qc_image(ctx, {"deliverable_id": "d1"})
    logo = [c for c in report["checks"] if c["name"] == "logo_present"]
    assert logo and all(c["passed"] is False for c in logo)
