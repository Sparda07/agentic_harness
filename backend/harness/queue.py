"""SQLite-backed job queue: lanes, leases, dependencies, retries and cancellation.

Statuses: waiting, queued, running, retry_wait, succeeded, failed, cancelling, cancelled.
"""
from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta, timezone

from harness import db

LANE_CAPS = {"llm": 1, "cpu": 1, "net": 2, "light": 2}
CONFLICTS = {"llm": ("cpu",), "cpu": ("llm",)}  # never run cpu alongside llm
LEASE_S = 60
HEARTBEAT_S = 15
MAX_ATTEMPTS = 3
BACKOFF_S = (30, 120, 600)
WAIT_S = 30


def _now(now: datetime | None = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds")


def add_task(conn: sqlite3.Connection, job_id: str, type: str, lane: str, input: dict,
             depends_on: list[str] | None = None, deliverable_id: str | None = None) -> str:
    if lane not in LANE_CAPS:
        raise ValueError(f"unknown lane: {lane}")
    depends_on = depends_on or []
    task_id = db.new_id("t_")
    pending = 0
    if depends_on:
        marks = ",".join("?" * len(depends_on))
        pending = conn.execute(
            f"SELECT COUNT(*) FROM task WHERE id IN ({marks}) AND status!='succeeded'", depends_on
        ).fetchone()[0]
    status = "waiting" if pending else "queued"
    stamp = db.now()
    conn.execute(
        "INSERT INTO task(id, job_id, deliverable_id, type, lane, status, input, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (task_id, job_id, deliverable_id, type, lane, status, db.dumps(input), stamp, stamp),
    )
    for dep in depends_on:
        conn.execute("INSERT INTO task_dependency(task_id, depends_on_id) VALUES (?,?)", (task_id, dep))
    return task_id


def claim(conn: sqlite3.Connection, lane: str, worker_id: str, now: datetime | None = None) -> dict | None:
    """Claim the oldest runnable task in a lane with one atomic UPDATE."""
    t = _now(now)
    conflicts = CONFLICTS.get(lane, ())
    conflict_sql = ""
    if conflicts:
        marks = ",".join("?" * len(conflicts))
        conflict_sql = f"AND NOT EXISTS (SELECT 1 FROM task r WHERE r.status='running' AND r.lane IN ({marks}))"
    sql = f"""
        UPDATE task SET status='running', lease_until=?, attempts=attempts+1, worker_id=?, updated_at=?
        WHERE id = (
            SELECT t.id FROM task t JOIN job j ON j.id = t.job_id
            WHERE t.lane=? AND t.status IN ('queued','retry_wait')
              AND (t.run_after IS NULL OR t.run_after <= ?)
              AND j.cancel_requested = 0
              AND (SELECT COUNT(*) FROM task r WHERE r.lane=? AND r.status='running') < ?
              {conflict_sql}
            ORDER BY t.created_at, t.rowid LIMIT 1)
        RETURNING *"""
    params = [_ts(t + timedelta(seconds=LEASE_S)), worker_id, _ts(t), lane, _ts(t), lane, LANE_CAPS[lane], *conflicts]
    r = conn.execute(sql, params).fetchone()
    if r is None:
        return None
    task = dict(r)
    task["input"] = db.loads(task["input"]) or {}
    return task


def heartbeat(conn: sqlite3.Connection, task_id: str) -> None:
    t = _now()
    conn.execute("UPDATE task SET lease_until=? WHERE id=? AND status IN ('running','cancelling')",
                 (_ts(t + timedelta(seconds=LEASE_S)), task_id))


def _release_dependents(conn: sqlite3.Connection, task_id: str) -> None:
    for (dep_id,) in conn.execute(
        "SELECT d.task_id FROM task_dependency d JOIN task t ON t.id=d.task_id"
        " WHERE d.depends_on_id=? AND t.status='waiting'", (task_id,)
    ).fetchall():
        pending = conn.execute(
            "SELECT COUNT(*) FROM task_dependency d JOIN task t ON t.id=d.depends_on_id"
            " WHERE d.task_id=? AND t.status!='succeeded'", (dep_id,)
        ).fetchone()[0]
        if not pending:
            conn.execute("UPDATE task SET status='queued', updated_at=? WHERE id=?", (db.now(), dep_id))


def succeed(conn: sqlite3.Connection, task_id: str, output: dict) -> None:
    conn.execute(
        "UPDATE task SET status='succeeded', output=?, lease_until=NULL, error=NULL, error_kind=NULL,"
        " updated_at=? WHERE id=?",
        (db.dumps(output), db.now(), task_id),
    )
    _release_dependents(conn, task_id)


def _fail_dependents(conn: sqlite3.Connection, task_id: str) -> None:
    for (dep_id,) in conn.execute(
        "SELECT d.task_id FROM task_dependency d JOIN task t ON t.id=d.task_id"
        " WHERE d.depends_on_id=? AND t.status IN ('waiting','queued')", (task_id,)
    ).fetchall():
        conn.execute(
            "UPDATE task SET status='failed', error=?, error_kind='upstream', updated_at=? WHERE id=?",
            (f"upstream failed: {task_id}", db.now(), dep_id),
        )
        _fail_dependents(conn, dep_id)


def fail(conn: sqlite3.Connection, task_id: str, error: str, kind: str, now: datetime | None = None) -> str:
    """Record a failure. Transient errors get backoff retries; everything else fails now."""
    attempts = conn.execute("SELECT attempts FROM task WHERE id=?", (task_id,)).fetchone()[0]
    t = _now(now)
    if kind == "transient" and attempts < MAX_ATTEMPTS:
        base = BACKOFF_S[min(attempts, len(BACKOFF_S)) - 1]
        delay = base * random.uniform(0.9, 1.1)
        conn.execute(
            "UPDATE task SET status='retry_wait', run_after=?, lease_until=NULL, error=?, error_kind=?,"
            " updated_at=? WHERE id=?",
            (_ts(t + timedelta(seconds=delay)), error, kind, _ts(t), task_id),
        )
        return "retry_wait"
    conn.execute(
        "UPDATE task SET status='failed', lease_until=NULL, error=?, error_kind=?, updated_at=? WHERE id=?",
        (error, kind, _ts(t), task_id),
    )
    _fail_dependents(conn, task_id)
    return "failed"


def requeue_expired(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    t = _ts(_now(now))
    cur = conn.execute(
        "UPDATE task SET status='queued', lease_until=NULL, worker_id=NULL, updated_at=?"
        " WHERE status='running' AND lease_until < ?", (t, t)
    )
    conn.execute(
        "UPDATE task SET status='cancelled', lease_until=NULL, updated_at=?"
        " WHERE status='cancelling' AND lease_until < ?", (t, t)
    )
    return cur.rowcount


def cancel_job(conn: sqlite3.Connection, job_id: str) -> None:
    stamp = db.now()
    conn.execute("UPDATE job SET cancel_requested=1, updated_at=? WHERE id=?", (stamp, job_id))
    conn.execute(
        "UPDATE task SET status='cancelled', updated_at=? WHERE job_id=?"
        " AND status IN ('waiting','queued','retry_wait')", (stamp, job_id)
    )
    conn.execute("UPDATE task SET status='cancelling', updated_at=? WHERE job_id=? AND status='running'",
                 (stamp, job_id))


def finish_cancel(conn: sqlite3.Connection, task_id: str) -> None:
    conn.execute("UPDATE task SET status='cancelled', lease_until=NULL, updated_at=? WHERE id=?",
                 (db.now(), task_id))


def wait(conn: sqlite3.Connection, task_id: str, reason: str, seconds: int = WAIT_S) -> None:
    """Put a task back without using an attempt, e.g. while a model is missing."""
    t = _now()
    job_id = conn.execute("SELECT job_id FROM task WHERE id=?", (task_id,)).fetchone()[0]
    conn.execute(
        "UPDATE task SET status='queued', attempts=MAX(attempts-1,0), lease_until=NULL,"
        " run_after=?, error=?, updated_at=? WHERE id=?",
        (_ts(t + timedelta(seconds=seconds)), reason, _ts(t), task_id),
    )
    conn.execute("UPDATE job SET needs=?, updated_at=? WHERE id=?", (reason, _ts(t), job_id))


def is_cancelled(conn: sqlite3.Connection, job_id: str) -> bool:
    r = conn.execute("SELECT cancel_requested FROM job WHERE id=?", (job_id,)).fetchone()
    return bool(r and r[0])
