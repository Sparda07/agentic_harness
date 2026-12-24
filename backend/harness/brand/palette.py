"""Brand colours read from a logo: the main colour becomes primary (darkened until white text on it is
readable), the next distinct colour secondary, and a bright distinct colour the accent (the call-to-action
button, which carries primary-coloured text)."""
from __future__ import annotations

import math

from PIL import Image

DEFAULT_ACCENT = "#F8BD23"
MIN_SHARE = 0.03      # smaller colour clusters are edges and anti-aliasing
DISTINCT = 60         # RGB distance for two colours to count as different
WHITE_TEXT = 4.5      # WCAG contrast for normal text


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, int(round(c)))) for c in rgb))


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _luminance(rgb) -> float:
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_with_white(colour: str) -> float:
    return 1.05 / (_luminance(_rgb(colour)) + 0.05)


def _darken(rgb) -> tuple[int, int, int]:
    while 1.05 / (_luminance(rgb) + 0.05) < WHITE_TEXT:
        rgb = tuple(c * 0.92 for c in rgb)
    return tuple(int(round(c)) for c in rgb)


def _saturation(rgb) -> float:
    hi, lo = max(rgb), min(rgb)
    return 0.0 if hi == 0 else (hi - lo) / hi


def _clusters(im: Image.Image) -> list[tuple[float, tuple[int, int, int]]]:
    """(share, colour) of the logo's visible, non-white colours, biggest first."""
    im = im.convert("RGBA")
    im.thumbnail((200, 200))
    data = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
    pixels = [p[:3] for p in data if p[3] > 200 and min(p[:3]) <= 235]
    if not pixels:
        return []
    strip = Image.new("RGB", (len(pixels), 1))
    strip.putdata(pixels)
    q = strip.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    palette = q.getpalette()
    found = sorted(((n / len(pixels), tuple(palette[i * 3:i * 3 + 3])) for n, i in q.getcolors()), reverse=True)
    merged: list[list] = []
    for share, rgb in found:
        for m in merged:
            if math.dist(m[1], rgb) < 40:
                m[0] += share
                break
        else:
            merged.append([share, rgb])
    return [(s, c) for s, c in sorted(merged, reverse=True) if s >= MIN_SHARE]


def colors_from_logo(im: Image.Image) -> dict | None:
    """{"primary", "secondary", "accent"} as #RRGGBB, or None when the logo has no colour to use."""
    clusters = _clusters(im)
    if not clusters:
        return None
    main = clusters[0][1]
    primary = _darken(main)
    others = [c for _, c in clusters[1:] if math.dist(c, main) > DISTINCT]
    secondary = others[0] if others else tuple(c + (255 - c) * 0.35 for c in primary)
    candidates = [c for c in [main, *others] if math.dist(c, primary) > DISTINCT
                  and math.dist(c, secondary) > DISTINCT and _luminance(c) > 0.3]
    accent = _hex(max(candidates, key=_saturation)) if candidates else DEFAULT_ACCENT
    return {"primary": _hex(primary), "secondary": _hex(secondary), "accent": accent}
