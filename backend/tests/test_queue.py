from datetime import datetime, timedelta, timezone

from harness import queue
from tests.helpers import make_job


def status(conn, task_id):
    return conn.execute("SELECT status FROM task WHERE id=?", (task_id,)).fetchone()[0]


def at(seconds):
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


def test_dependency_release(conn):
    make_job(conn)
    a = queue.add_task(conn, "j1", "plan.concepts", "llm", {})
    b = queue.add_task(conn, "j1", "plan.details", "llm", {}, depends_on=[a])
    assert status(conn, a) == "queued" and status(conn, b) == "waiting"
    claimed = queue.claim(conn, "llm", "w1")
    assert claimed["id"] == a
    queue.succeed(conn, a, {"ok": True})
    assert status(conn, b) == "queued"


def test_lane_cap_net_two(conn):
    make_job(conn)
    for _ in range(3):
        queue.add_task(conn, "j1", "image.background", "net", {})
    assert queue.claim(conn, "net", "w1") is not None
    assert queue.claim(conn, "net", "w2") is not None
    assert queue.claim(conn, "net", "w3") is None


def test_cpu_not_with_llm(conn):
    make_job(conn)
    queue.add_task(conn, "j1", "plan.concepts", "llm", {})
    queue.add_task(conn, "j1", "local.generate", "cpu", {})
    assert queue.claim(conn, "llm", "w1") is not None
    assert queue.claim(conn, "cpu", "w2") is None


def test_transient_backoff_then_failed(conn):
    make_job(conn)
    t = queue.add_task(conn, "j1", "image.background", "net", {})
    queue.claim(conn, "net", "w1")
    assert queue.fail(conn, t, "timeout", "transient") == "retry_wait"
    run_after = datetime.fromisoformat(conn.execute("SELECT run_after FROM task WHERE id=?", (t,)).fetchone()[0])
    ahead = (run_after - datetime.now(timezone.utc)).total_seconds()
    assert 26 <= ahead <= 33
    assert queue.claim(conn, "net", "w1") is None  # not before run_after
    assert queue.claim(conn, "net", "w1", now=at(40))["id"] == t
    assert queue.fail(conn, t, "timeout", "transient") == "retry_wait"
    assert queue.claim(conn, "net", "w1", now=at(200))["id"] == t
    assert queue.fail(conn, t, "timeout", "transient") == "failed"


def test_failed_dependency_fails_dependents(conn):
    make_job(conn)
    a = queue.add_task(conn, "j1", "image.background", "net", {})
    b = queue.add_task(conn, "j1", "image.compose", "light", {}, depends_on=[a])
    c = queue.add_task(conn, "j1", "qc.image", "light", {}, depends_on=[b])
    queue.claim(conn, "net", "w1")
    queue.fail(conn, a, "bad input", "permanent")
    assert status(conn, b) == "failed" and status(conn, c) == "failed"
    assert "upstream" in conn.execute("SELECT error FROM task WHERE id=?", (c,)).fetchone()[0]


def test_expired_lease_requeued_and_rerun_replaces_output(conn):
    make_job(conn)
    t = queue.add_task(conn, "j1", "image.compose", "light", {})
    queue.claim(conn, "light", "w1")
    conn.execute("UPDATE task SET lease_until=? WHERE id=?", ((at(-5)).isoformat(), t))
    assert queue.requeue_expired(conn) == 1
    again = queue.claim(conn, "light", "w2")
    assert again["id"] == t and again["attempts"] == 2
    queue.succeed(conn, t, {"files": ["a.png"]})
    queue.succeed(conn, t, {"files": ["b.png"]})
    rows = conn.execute("SELECT output FROM task WHERE id=?", (t,)).fetchall()
    assert len(rows) == 1 and "b.png" in rows[0][0]


def test_cancel_job(conn):
    make_job(conn)
    a = queue.add_task(conn, "j1", "image.background", "net", {})
    b = queue.add_task(conn, "j1", "image.compose", "light", {}, depends_on=[a])
    c = queue.add_task(conn, "j1", "image.background", "net", {})
    queue.claim(conn, "net", "w1")
    queue.cancel_job(conn, "j1")
    statuses = {status(conn, a), status(conn, b), status(conn, c)}
    assert status(conn, a) in ("cancelling", "cancelled")
    assert status(conn, b) == "cancelled" and status(conn, c) in ("cancelled", "cancelling")
    assert "queued" not in statuses
    assert queue.claim(conn, "net", "w2") is None


def test_wait_does_not_use_an_attempt(conn):
    make_job(conn)
    t = queue.add_task(conn, "j1", "plan.concepts", "llm", {})
    queue.claim(conn, "llm", "w1")
    queue.wait(conn, t, "Model not installed: run ollama pull qwen3:4b")
    row = conn.execute("SELECT status, attempts FROM task WHERE id=?", (t,)).fetchone()
    assert row["status"] == "queued" and row["attempts"] == 0
    assert "ollama pull" in conn.execute("SELECT needs FROM job WHERE id='j1'").fetchone()[0]
