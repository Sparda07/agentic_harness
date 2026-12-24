import pytest

from harness import events, filestore, secrets, settings

TABLES = {
    "brand", "brand_asset", "campaign", "job", "task", "task_dependency",
    "deliverable", "asset", "review_event", "provider_call", "guardrail_event",
    "feedback_note", "setting", "job_event",
}


def test_wal_mode(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_all_tables_exist(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert TABLES <= names


def test_write_atomic_leaves_no_temp():
    target = settings.DATA / "jobs" / "j1" / "plan.json"
    filestore.write_atomic(target, b'{"a": 1}')
    assert target.read_bytes() == b'{"a": 1}'
    assert not list(target.parent.glob("*.tmp"))


def test_inside_data_rejects_escape():
    with pytest.raises(filestore.PathOutsideData):
        filestore.inside_data(settings.DATA / ".." / "outside.txt")
    assert filestore.inside_data(settings.DATA / "jobs" / "x.png").is_absolute()


def test_redact_hides_known_secret():
    secrets.set("cloudflare_api_token", "abcDEF1234567890secretvalue")
    text = "Authorization: Bearer abcDEF1234567890secretvalue failed"
    assert "abcDEF1234567890secretvalue" not in secrets.redact(text)
    assert "***" in secrets.redact(text)


def test_events_since(conn):
    conn.execute("INSERT INTO brand(id, company_name, brand_name) VALUES ('b','c','n')")
    conn.execute("INSERT INTO campaign(id, brand_id, brief) VALUES ('c1','b','{}')")
    conn.execute("INSERT INTO job(id, campaign_id, idempotency_key, status) VALUES ('j1','c1','k1','running')")
    first = events.emit(conn, "j1", "task_started", {"n": 1})
    events.emit(conn, "j1", "task_succeeded", {"n": 2})
    events.emit(conn, "j1", "job_completed", {"n": 3})
    later = events.since(conn, "j1", first)
    assert [e["type"] for e in later] == ["task_succeeded", "job_completed"]
    assert later[0]["data"] == {"n": 2}
