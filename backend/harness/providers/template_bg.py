"""Template background: a brand-coloured gradient with soft shapes. No AI, always available."""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from harness import filestore

NAME = "template_background"


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


class TemplateBackground:
    name = NAME
    hosted = False
    model = "brand-gradient-v1"
    units = 0.0

    def configured(self) -> bool:
        return True

    def generate_to(self, req, render_pack: dict, out: Path) -> Path:
        w, h = int(req.width), int(req.height)
        colours = render_pack.get("gradient") or [render_pack.get("colors", {}).get("primary", "#2B3175"),
                                                  render_pack.get("colors", {}).get("secondary", "#CC1579")]
        a, b = _rgb(colours[0]), _rgb(colours[-1])
        # Diagonal gradient from the first brand colour to the last.
        small = Image.new("RGB", (64, 64))
        px = small.load()
        for y in range(64):
            for x in range(64):
                t = min(1.0, (x + y) / 126)
                px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
        img = small.resize((w, h), Image.BICUBIC)
        # Soft translucent circles, placed from the seed so a regenerate looks different.
        rnd = random.Random(int(req.seed or 0))
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        for _ in range(7):
            r = rnd.randint(w // 8, w // 2)
            cx, cy = rnd.randint(-r // 2, w), rnd.randint(-r // 2, h)
            alpha = rnd.randint(18, 42)
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, alpha))
        layer = layer.filter(ImageFilter.GaussianBlur(max(w, h) // 60))
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
        tmp = Path(out).with_suffix(".tmp.png")
        filestore.inside_data(tmp)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        img.save(tmp, "PNG")
        tmp.replace(out)
        return Path(out)
