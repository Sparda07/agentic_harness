"""Post designs (templates): which exist, where each puts the picture, and that each renders every size."""
import pytest
from PIL import Image

from harness.render import templates


def test_three_designs_with_bangla_names():
    assert templates.available() == ["post_classic", "post_bold", "post_split"]
    assert [templates.display_name(t) for t in templates.available()] == ["ক্লাসিক", "বোল্ড", "স্প্লিট"]
    assert templates.display_name("nope") == "nope"


def test_next_design_cycles():
    assert templates.next_after("post_classic") == "post_bold"
    assert templates.next_after("post_split") == "post_classic"
    assert templates.next_after("") == "post_bold"


@pytest.mark.parametrize("name, wanted", [("বোল্ড", "post_bold"), ("bold", "post_bold"), ("স্প্লিট", "post_split"),
                                          ("ক্লাসিক", "post_classic"), ("split", "post_split")])
def test_a_design_can_be_named(name, wanted):
    assert templates.find(f"{name} ডিজাইন করো") == wanted


@pytest.mark.parametrize("tid, size, box", [
    ("post_classic", (1080, 1350), (1080, 1350)), ("post_classic", (1080, 1080), (1080, 1080)),
    ("post_bold", (1200, 1200), (1200, 1200)),
    ("post_split", (1080, 1350), (1080, 756)), ("post_split", (1080, 1080), (1080, 540)),
    # Story: pictures arrive as 1024 squares, so a tall post shows a sharp square on top, not a blown-up crop.
    ("post_classic", (1080, 1920), (1080, 1080)), ("post_split", (1080, 1920), (1080, 1080)),
])
def test_where_each_design_puts_the_picture(tid, size, box):
    assert templates.picture_box(tid, *size) == box


# --- real renders (Edge) ---------------------------------------------------------------------------------------

from tests.test_render import SLOTS, background, pack, renderer  # noqa: E402,F401  (fixtures)


@pytest.mark.edge
@pytest.mark.parametrize("tid", ["post_bold", "post_split"])
@pytest.mark.parametrize("size", [(1080, 1350), (1080, 1080), (1080, 1920), (1200, 1200)])
def test_new_designs_render_every_size_without_overflow(renderer, pack, background, isolated, tid, size):  # noqa: F811
    out = isolated / "out" / f"{tid}_{size[0]}x{size[1]}.png"
    report = renderer.render(tid, SLOTS, pack, size, out, background)
    with Image.open(out) as im:
        assert im.size == size
    assert report.overflow is False and report.logo_box[2] > 50


@pytest.mark.edge
def test_split_has_a_brand_colour_panel_under_the_picture(renderer, pack, background, isolated):  # noqa: F811
    out = isolated / "out" / "split.png"
    renderer.render("post_split", {**SLOTS, "subline": ""}, pack, (1080, 1350), out, background)
    with Image.open(out) as im:
        r, g, b = im.convert("RGB").getpixel((1060, 800))  # right edge of the panel, away from the text
    assert (r, g, b) == (0x2B, 0x31, 0x75)


@pytest.mark.edge
def test_a_carousel_slide_number_shows_in_the_badge(renderer, pack, background, isolated):  # noqa: F811
    report = renderer.render("post_classic", {**SLOTS, "badge": "১/৩"}, pack, (1080, 1350),
                             isolated / "out" / "badge.png", background)
    assert "badge" in report.text_boxes and report.overflow is False
