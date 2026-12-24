"""Image Provider Router: picks a background source, with fallback, quota, cache and logging.

Order of decisions (image-generation-workflow.md):
1. skip adapters the brand's data policy forbids
2. skip adapters whose circuit breaker is open (3 failures in a row → 10 minutes)
3. skip adapters above 90% of their free allocation
4. call the first remaining adapter with its timeout
5. transient error: retry once, then move on; quota error: move on at once
6. log every call in PROVIDER_CALL
"""
from __future__ import annotations

import hashlib
import io
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from harness import db, filestore, secrets, settings
from harness.errors import PermanentError, ProviderConfigError, QuotaError, RefusalError, TransientError
from harness.imaging import processor

FAILURES = ("error", "timeout", "config_error", "blank", "refused")
BREAKER_FAILS = 3
BREAKER_MINUTES = 10


@dataclass
class BackgroundRequest:
    prompt: str
    negative_prompt: str = ""
    width: int = 1080
    height: int = 1350
    seed: int = 0
    out_dir: Path | None = None
    steps: int = 4
    template_only: bool = False


@dataclass
class ImageAsset:
    path: str
    width: int
    height: int
    provider: str
    model: str
    seed: int
    fallback_note: str | None = None
    cached: bool = False
    notes: list[str] = field(default_factory=list)


def _today_start() -> str:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="milliseconds")


def usage_today(conn, provider: str) -> float:
    """Units used today, including other services that share this provider's allocation (allocation.shared_by)."""
    alloc = (settings.load_yaml("providers.yaml").get(provider, {}).get("allocation") or {})
    names = [provider, *alloc.get("shared_by", [])]
    r = conn.execute(f"SELECT COALESCE(SUM(units_used),0) FROM provider_call WHERE provider IN ({','.join('?' * len(names))})"
                     " AND at>=?", (*names, _today_start())).fetchone()
    return float(r[0])


def breaker_open(conn, provider: str) -> bool:
    rows = conn.execute(
        "SELECT outcome, at FROM provider_call WHERE provider=? AND outcome!='cache_hit' ORDER BY at DESC, rowid DESC LIMIT ?",
        (provider, BREAKER_FAILS)).fetchall()
    if len(rows) < BREAKER_FAILS or any(r["outcome"] not in FAILURES for r in rows):
        return False
    newest = datetime.fromisoformat(rows[0]["at"])
    return datetime.now(timezone.utc) - newest < timedelta(minutes=BREAKER_MINUTES)


def quota_exhausted(conn, provider: str) -> bool:
    r = conn.execute(
        "SELECT outcome FROM provider_call WHERE provider=? AND outcome!='cache_hit' AND at>=? ORDER BY at DESC, rowid DESC LIMIT 1",
        (provider, _today_start())).fetchone()
    return bool(r and r["outcome"] == "quota")


class Router:
    def __init__(self, conn, spec, guardrails, adapters: dict, snapshot: dict):
        self.conn = conn
        self.spec = spec
        self.guard = guardrails
        self.adapters = adapters
        self.snapshot = snapshot or {}
        self.providers = settings.load_yaml("providers.yaml")

    def label(self, name: str) -> str:
        return self.providers.get(name, {}).get("label", name)

    def usage(self) -> dict[str, tuple[float, float]]:
        out = {}
        for name, cfg in self.providers.items():
            alloc = (cfg.get("allocation") or {})
            if alloc.get("per") == "day" and alloc.get("units"):
                out[name] = (usage_today(self.conn, name), float(alloc["units"]))
        return out

    def _log(self, task_id, name, model, outcome, started, units=0.0, detail=""):
        self.conn.execute(
            "INSERT INTO provider_call(id, task_id, provider, model_version, outcome, latency_ms, units_used, detail, at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (db.new_id("pc_"), task_id, name, model, outcome, int((time.monotonic() - started) * 1000), units,
             secrets.redact(detail)[:500], db.now()))

    def _cache_path(self, name: str, model: str, req: BackgroundRequest) -> Path:
        key = json.dumps([name, model, req.prompt, req.negative_prompt, req.seed, req.width, req.height, req.steps])
        return filestore.cache_dir("images") / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()}.png"

    def _finish(self, src: Path, req: BackgroundRequest, name: str, model: str, notes: list[str], cached=False) -> ImageAsset:
        out_dir = Path(req.out_dir or filestore.cache_dir("images"))
        target = out_dir / "background.png"
        filestore.write_atomic(target, Path(src).read_bytes())
        info = processor.verify(target)
        note = None
        if notes:
            note = (f"{self.label(name)} ({'; '.join(notes)})" if name != "template_background"
                    else f"Template background ({'; '.join(notes)})")
        return ImageAsset(path=str(target), width=info.width, height=info.height, provider=name, model=model,
                          seed=req.seed, fallback_note=note, cached=cached, notes=notes)

    def _guard_refusal(self, job_id, task_id, result):
        if job_id:
            self.guard.record(job_id, [result], "tool", task_id=task_id)

    def generate(self, req: BackgroundRequest, task_id: str | None = None, job_id: str | None = None) -> ImageAsset:
        notes: list[str] = []
        if req.template_only:
            notes.append("template only, chosen in the brief")
        order = [] if req.template_only else [a for a in self.spec.enabled_adapters() if a != "template_background"]
        usage = self.usage()
        for name in order:
            adapter = self.adapters.get(name)
            label = self.label(name)
            if adapter is None or not adapter.configured():
                notes.append(f"{label}: not configured")
                continue
            check = self.guard.check_tool(self.spec, name, {"prompt": req.prompt}, usage)
            if not check.ok:
                self._guard_refusal(job_id, task_id, check)
                notes.append(f"{label}: daily quota used" if check.rule == "quota_guard"
                             else f"{label}: not allowed by the brand's data policy" if check.rule == "data_policy"
                             else f"{label}: refused ({check.rule})")
                continue
            if quota_exhausted(self.conn, name):
                notes.append(f"{label}: quota used until 06:00 Bangladesh time")
                continue
            if breaker_open(self.conn, name):
                notes.append(f"{label}: paused after 3 failures")
                continue
            model = getattr(adapter, "model", name)
            cache = self._cache_path(name, model, req)
            if cache.exists():
                self._log(task_id, name, model, "cache_hit", time.monotonic())
                return self._finish(cache, req, name, model, notes, cached=True)
            prompt, rewritten, tries = req.prompt, False, 0
            while True:
                started = time.monotonic()
                tries += 1
                try:
                    raw = adapter.generate(prompt)
                    png = io.BytesIO()
                    Image.open(io.BytesIO(raw)).convert("RGB").save(png, "PNG")
                    filestore.write_atomic(cache, png.getvalue())
                    try:
                        processor.verify(cache)
                    except processor.ImageRejected as exc:
                        cache.unlink(missing_ok=True)
                        self._log(task_id, name, model, "blank", started, getattr(adapter, "units", 0.0), str(exc))
                        notes.append(f"{label}: returned a blank or broken image")
                        break
                    self._log(task_id, name, model, "ok", started, getattr(adapter, "units", 0.0))
                    return self._finish(cache, req, name, model, notes)
                except QuotaError as exc:
                    self._log(task_id, name, model, "quota", started, 0, str(exc))
                    notes.append(f"{label}: quota used")
                    break
                except ProviderConfigError as exc:
                    self._log(task_id, name, model, "config_error", started, 0, str(exc))
                    notes.append(f"{label}: token rejected" if "rejected" in str(exc) else f"{label}: not configured")
                    break
                except RefusalError as exc:
                    self._log(task_id, name, model, "refused", started, 0, str(exc))
                    if rewritten:
                        notes.append(f"{label}: prompt refused")
                        break
                    style = self.snapshot.get("image_style_pack", {}).get("style_words", "")
                    prompt, rewritten = f"{style}, calm everyday scene, no text, no letters, no logos", True
                except TransientError as exc:
                    self._log(task_id, name, model, "timeout" if "timeout" in str(exc) else "error", started, 0, str(exc))
                    if tries >= 2:
                        notes.append(f"{label}: unavailable ({exc})")
                        break
                except (PermanentError, OSError, ValueError) as exc:
                    self._log(task_id, name, model, "error", started, 0, str(exc))
                    notes.append(f"{label}: failed ({exc})")
                    break
        if "template_background" not in self.spec.enabled_adapters():
            raise PermanentError("No image source available: " + "; ".join(notes))
        tb = self.adapters["template_background"]
        out_dir = Path(req.out_dir or filestore.cache_dir("images"))
        started = time.monotonic()
        path = tb.generate_to(req, self.snapshot.get("render_pack", {}), out_dir / "background_template.png")
        self._log(task_id, "template_background", tb.model, "ok", started)
        return self._finish(path, req, "template_background", tb.model, notes)
