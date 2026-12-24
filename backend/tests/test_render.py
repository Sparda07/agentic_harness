import json
import shutil

import pytest
from PIL import Image, ImageStat

from harness import filestore, settings
from harness.render.renderer import Renderer

pytestmark = pytest.mark.edge

RENDER_PACK = None


@pytest.fixture(scope="module")
def renderer():
    r = Renderer()
    yield r
    r.close()


@pytest.fixture
def pack(isolated):
    """A render pack that points at the real SU logo and fonts, copied into the test data folder."""
    src = settings.DEFAULT_DATA / "brands" / "su"
    if not (src / "logo").exists():
        pytest.skip("run scripts/seed_su_brand.py first")
    dst = isolated / "brands" / "su"
    shutil.copytree(src, dst)
    fonts = {fam: [str(p) for p in sorted((dst / "fonts").glob(prefix + "*.ttf"))]
             for fam, prefix in (("Poppins", "Poppins"), ("Hind Siliguri", "HindSiliguri"))}
    return {"logo_light": str(dst / "logo" / "su-horizontal-lockup-color.png"),
            "logo_dark": str(dst / "logo" / "su-horizontal-lockup-white.png"),
            "colors": {"primary": "#2B3175", "secondary": "#CC1579", "accent": "#F8BD23",
                       "text_on_dark": "#FFFFFF", "text_on_light": "#1E2A78"},
            "gradient": ["#323075", "#CC1579"], "footer": "Hotline 16701  ·  su.edu.bd",
            "fonts": {"display": "Poppins", "body": "Poppins", "bangla": "Hind Siliguri", "files": fonts},
            "template_id": "post_classic"}


@pytest.fixture
def background(isolated):
    path = isolated / "bg.png"
    img = Image.radial_gradient("L").resize((1080, 1350)).convert("RGB")
    img.save(path)
    return path


SLOTS = {"headline": "স্বপ্ন গড়ো, ভবিষ্যৎ গড়ো", "subline": "স্প্রিং ২০২৭ সেশনে ভর্তি চলছে",
         "cta": "আজই আবেদন করো", "badge": ""}


def test_render_exact_size(renderer, pack, background, isolated):
    out = isolated / "out" / "post.png"
    report = renderer.render("post_classic", SLOTS, pack, (1080, 1350), out, background)
    with Image.open(out) as im:
        assert im.size == (1080, 1350)
    assert report.overflow is False


def test_square_and_story_sizes(renderer, pack, background, isolated):
    for size in ((1080, 1080), (1080, 1920), (1200, 1200)):
        out = isolated / "out" / f"{size[0]}x{size[1]}.png"
        renderer.render("post_classic", SLOTS, pack, size, out, background)
        with Image.open(out) as im:
            assert im.size == size


def test_bangla_headline_renders(renderer, pack, background, isolated):
    out = isolated / "out" / "bn.png"
    report = renderer.render("post_classic", SLOTS, pack, (1080, 1350), out, background)
    box = report.text_boxes["headline"]
    with Image.open(out) as im:
        crop = im.crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).convert("L")
        assert ImageStat.Stat(crop).stddev[0] > 20  # glyphs were drawn
    assert report.font_sizes["headline"] >= 40


def test_long_headline_reports_overflow(renderer, pack, background, isolated):
    long = "ভর্তি চলছে " * 30
    report = renderer.render("post_classic", {**SLOTS, "headline": long}, pack, (1080, 1350),
                             isolated / "out" / "long.png", background)
    assert report.overflow is True
    assert report.font_sizes["headline"] == report.min_sizes["headline"]


def test_logo_box_reported(renderer, pack, background, isolated):
    report = renderer.render("post_classic", SLOTS, pack, (1080, 1350), isolated / "out" / "logo.png", background)
    x, y, w, h = report.logo_box
    assert w > 100 and h > 30 and x >= 0 and y >= 0


def test_brand_name_shown_when_there_is_no_logo(renderer, pack, background, isolated):
    out = isolated / "out" / "wordmark.png"
    report = renderer.render("post_classic", SLOTS, {**pack, "logo_light": "", "logo_dark": "", "wordmark": "রহিম বেকারি"},
                             (1080, 1350), out, background)
    x, y, w, h = report.logo_box
    assert w > 100 and h > 20 and report.overflow is False


def test_no_mark_at_all_hides_the_chip(renderer, pack, background, isolated):
    out = isolated / "out" / "unbranded.png"
    report = renderer.render("post_classic", SLOTS, {**pack, "logo_light": "", "logo_dark": "", "wordmark": ""},
                             (1080, 1350), out, background)
    assert report.logo_box[2] == 0 and report.overflow is False
