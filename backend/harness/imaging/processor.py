"""Image Processor (Pillow): verify, crop and light adjustments. Never draws text."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps, ImageStat

MIN_SIDE = 512
BLANK_STDDEV = 8.0


class ImageRejected(ValueError):
    pass


@dataclass
class ImageInfo:
    width: int
    height: int
    mode: str
    stddev: float


def verify(path: Path) -> ImageInfo:
    """The file must decode, meet the minimum size and not be blank or a single colour."""
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()
            gray = im.convert("L")
            stddev = ImageStat.Stat(gray).stddev[0]
            info = ImageInfo(im.width, im.height, im.mode, stddev)
    except Exception as exc:  # noqa: BLE001 - any decode error means a broken file
        raise ImageRejected(f"broken image: {exc}") from exc
    if min(info.width, info.height) < MIN_SIDE:
        raise ImageRejected(f"image too small: {info.width}x{info.height}")
    if info.stddev <= BLANK_STDDEV:
        raise ImageRejected(f"blank or flat image (stddev {info.stddev:.1f})")
    return info


def crop_to(path: Path, width: int, height: int, out: Path, focus: tuple[float, float] = (0.5, 0.5)) -> Path:
    """Crop to the target aspect around a focus point, then resize to the exact size."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        target = width / height
        w, h = im.size
        if w / h > target:
            cw, ch = int(round(h * target)), h
        else:
            cw, ch = w, int(round(w / target))
        cx = min(max(int(focus[0] * w - cw / 2), 0), w - cw)
        cy = min(max(int(focus[1] * h - ch / 2), 0), h - ch)
        im = im.crop((cx, cy, cx + cw, cy + ch)).resize((width, height), Image.LANCZOS)
        im = ImageEnhance.Sharpness(im).enhance(1.08)
        im = ImageEnhance.Color(im).enhance(1.04)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp.png")
        im.save(tmp, "PNG")
        tmp.replace(out)
    return out
