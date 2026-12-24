"""Brand colours read from an uploaded logo."""
from PIL import Image, ImageDraw

from harness.brand.palette import colors_from_logo, contrast_with_white


def _hex_rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _near(a: str, b: str, tol: int = 40) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(_hex_rgb(a), _hex_rgb(b)))


def logo(*shapes, size=(400, 200), bg=(255, 255, 255, 255)) -> Image.Image:
    im = Image.new("RGBA", size, bg)
    d = ImageDraw.Draw(im)
    for box, colour in shapes:
        d.rectangle(box, fill=colour)
    return im


def test_the_main_logo_colour_becomes_primary_and_the_next_secondary():
    im = logo(((0, 0, 260, 200), (192, 57, 43, 255)), ((270, 40, 400, 160), (31, 78, 153, 255)))
    c = colors_from_logo(im)
    assert _near(c["primary"], "#C0392B") and _near(c["secondary"], "#1F4E99")


def test_white_and_transparent_parts_are_ignored():
    im = logo(((100, 50, 300, 150), (30, 132, 73, 255)), bg=(0, 0, 0, 0))
    assert _near(colors_from_logo(im)["primary"], "#1E8449")


def test_a_light_main_colour_is_darkened_so_white_text_stays_readable():
    im = logo(((0, 0, 400, 200), (244, 194, 13, 255)))
    c = colors_from_logo(im)
    assert contrast_with_white(c["primary"]) >= 4.5


def test_a_logo_with_no_colour_gives_nothing():
    assert colors_from_logo(logo(bg=(255, 255, 255, 255))) is None
    assert colors_from_logo(logo(bg=(0, 0, 0, 0))) is None


def test_a_one_colour_logo_still_gets_a_distinct_secondary_and_an_accent():
    c = colors_from_logo(logo(((0, 0, 400, 200), (31, 78, 153, 255))))
    assert c["secondary"] != c["primary"] and c["accent"].startswith("#")
