"""File Store: atomic writes and the rule that every path stays inside data/."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from harness import settings


class PathOutsideData(ValueError):
    pass


def inside_data(path: Path) -> Path:
    resolved = Path(path).resolve()
    root = settings.DATA.resolve()
    if resolved != root and root not in resolved.parents:
        raise PathOutsideData(f"path is outside data/: {path}")
    return resolved


def write_atomic(path: Path, data: bytes) -> Path:
    target = inside_data(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)
    return target


def job_dir(job_id: str) -> Path:
    return settings.DATA / "jobs" / job_id


def task_dir(job_id: str, task_id: str) -> Path:
    return job_dir(job_id) / "tasks" / task_id


def deliverable_dir(job_id: str, deliverable_id: str) -> Path:
    return job_dir(job_id) / "deliverables" / deliverable_id


def brand_dir(brand_id: str) -> Path:
    return settings.DATA / "brands" / brand_id


def library_dir(brand_id: str, yyyy_mm: str, deliverable_id: str) -> Path:
    return settings.DATA / "library" / brand_id / yyyy_mm / deliverable_id


def cache_dir(kind: str) -> Path:
    return settings.DATA / "cache" / kind
