"""Template Renderer: draws every word of a post with a real browser engine (Microsoft Edge, headless).

Edge shapes Bangla correctly (conjuncts, vowel signs), which Pillow does not, so Pillow never draws text.
The picture model makes the picture; this template makes the message.

One browser per thread. A crash restarts the browser once, then the error goes to the caller.
"""
from __future__ import annotations

import json
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from harness import settings
from harness.render import templates

WEIGHTS = {"thin": 100, "extralight": 200, "light": 300, "regular": 400, "medium": 500,
           "semibold": 600, "bold": 700, "extrabold": 800, "black": 900}


class RenderError(RuntimeError):
    pass


@dataclass
class LayoutReport:
    overflow: bool
    font_sizes: dict[str, int]
    min_sizes: dict[str, int]
    logo_box: list[int]
    text_boxes: dict[str, list[int]] = field(default_factory=dict)
    fonts_ok: bool = True

    def to_dict(self) -> dict:
        return {"overflow": self.overflow, "font_sizes": self.font_sizes, "min_sizes": self.min_sizes,
                "logo_box": self.logo_box, "text_boxes": self.text_boxes, "fonts_ok": self.fonts_ok}


def _weight(path: str) -> int:
    stem = Path(path).stem.lower().split("-")[-1]
    return WEIGHTS.get(stem, 400)


def _font_faces(fonts: dict) -> str:
    files = fonts.get("files", {})
    css = []
    for alias, family in (("BrandDisplay", fonts.get("display")), ("BrandBody", fonts.get("body")),
                          ("BrandBangla", fonts.get("bangla"))):
        for path in files.get(family, []) if family else []:
            css.append(f'@font-face {{ font-family: "{alias}"; src: url("{Path(path).as_uri()}"); '
                       f"font-weight: {_weight(path)}; font-display: block; }}")
    return "\n".join(css)


def safe_zone(width: int, height: int) -> dict:
    zones = settings.load_yaml("platform_limits.yaml").get("safe_zones", {})
    return zones.get(f"{width}x{height}") or zones.get("default") or {"top": 64, "right": 64, "bottom": 64, "left": 64}


def _uri(path) -> str:
    return Path(path).resolve().as_uri() if path else ""


class Renderer:
    def __init__(self, templates: Path | None = None):
        self.templates = Path(templates or settings.TEMPLATES)
        self._local = threading.local()
        self._all: list = []
        self._lock = threading.Lock()

    # Browser lifecycle -------------------------------------------------
    def _browser(self):
        b = getattr(self._local, "browser", None)
        if b is not None and b.is_connected():
            return b
        from playwright.sync_api import sync_playwright
        pw = getattr(self._local, "pw", None) or sync_playwright().start()
        self._local.pw = pw
        try:
            b = pw.chromium.launch(channel="msedge", headless=True)
        except Exception as e:  # noqa: BLE001
            raise RenderError(f"Microsoft Edge could not start for rendering: {e}") from e
        self._local.browser = b
        with self._lock:
            self._all.append((pw, b))
        return b

    def close(self) -> None:
        with self._lock:
            pairs, self._all = self._all, []
        for pw, b in pairs:
            try:
                b.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                pw.stop()
            except Exception:  # noqa: BLE001
                pass
        self._local = threading.local()

    # Rendering ---------------------------------------------------------
    def _page_html(self, template_id: str, data: dict, fonts_css: str) -> str:
        folder = self.templates / template_id
        if not (folder / "template.html").exists():
            raise RenderError(f"template not found: {template_id}")
        html = (folder / "template.html").read_text(encoding="utf-8")
        html = html.replace("/*__FONTS__*/", fonts_css)
        html = html.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
        base = folder.resolve().as_uri() + "/"
        return html.replace("<head>", f'<head>\n<base href="{base}">', 1)

    def render(self, template_id: str, slots: dict, render_pack: dict, size: tuple[int, int],
               out_path: Path, background_path: Path | None) -> LayoutReport:
        width, height = int(size[0]), int(size[1])
        folder = self.templates / template_id
        limits = json.loads((folder / "slots.json").read_text(encoding="utf-8"))
        all_slots = {"headline": "", "subline": "", "cta": "", "badge": "", **slots}
        if "footer" not in slots:
            all_slots["footer"] = render_pack.get("footer", "")
        pack = {**render_pack,
                "logo_light": _uri(render_pack.get("logo_light")),
                "logo_dark": _uri(render_pack.get("logo_dark"))}
        data = {"size": [width, height], "slots": all_slots, "pack": pack, "limits": limits,
                "safe": safe_zone(width, height), "background": _uri(background_path),
                "picture": list(templates.picture_box(template_id, width, height))}
        html = self._page_html(template_id, data, _font_faces(render_pack.get("fonts", {})))
        for attempt in (1, 2):
            try:
                return self._shoot(html, width, height, Path(out_path))
            except RenderError:
                raise
            except Exception as e:  # noqa: BLE001  a crashed browser: restart once
                self._local.browser = None
                if attempt == 2:
                    raise RenderError(f"render failed: {e}") from e
        raise RenderError("unreachable")

    def _shoot(self, html: str, width: int, height: int, out: Path) -> LayoutReport:
        browser = self._browser()
        with tempfile.TemporaryDirectory(prefix="render-") as tmp:
            page_file = Path(tmp) / "render.html"
            page_file.write_text(html, encoding="utf-8")
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
            try:
                page = ctx.new_page()
                page.goto(page_file.as_uri(), wait_until="load")
                page.wait_for_function("window.__layout !== undefined", timeout=20000)
                layout = page.evaluate("window.__layout")
                out.parent.mkdir(parents=True, exist_ok=True)
                tmp_png = out.with_name(f".{out.name}.tmp.png")
                page.screenshot(path=str(tmp_png), clip={"x": 0, "y": 0, "width": width, "height": height},
                                type="png")
                tmp_png.replace(out)
            finally:
                ctx.close()
        return LayoutReport(overflow=bool(layout["overflow"]), font_sizes=layout["font_sizes"],
                            min_sizes=layout["min_sizes"], logo_box=layout["logo_box"],
                            text_boxes=layout["text_boxes"], fonts_ok=bool(layout.get("fonts_ok", True)))
