"""Job events, stored so the Studio can catch up after a reconnect."""
from __future__ import annotations

import sqlite3

from harness import db


def emit(conn: sqlite3.Connection, job_id: str, type: str, data: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO job_event(job_id, type, data, at) VALUES (?,?,?,?)",
        (job_id, type, db.dumps(data or {}), db.now()),
    )
    return cur.lastrowid


def since(conn: sqlite3.Connection, job_id: str, last_id: int = 0) -> list[dict]:
    rows = conn.execute(
        "SELECT id, type, data, at FROM job_event WHERE job_id=? AND id>? ORDER BY id",
        (job_id, last_id),
    ).fetchall()
    return [{"id": r["id"], "type": r["type"], "data": db.loads(r["data"]), "at": r["at"]} for r in rows]
