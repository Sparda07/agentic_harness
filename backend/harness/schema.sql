-- Data model from docs/architecture/high-level-architecture.md, plus JOB_EVENT for SSE catch-up.
CREATE TABLE IF NOT EXISTS brand (
    id TEXT PRIMARY KEY,
    company_name TEXT NOT NULL,
    brand_name TEXT NOT NULL,
    profile_version INTEGER NOT NULL DEFAULT 1,
    profile JSON NOT NULL DEFAULT '{}',
    voice JSON NOT NULL DEFAULT '{}',
    visual JSON NOT NULL DEFAULT '{}',
    rules JSON NOT NULL DEFAULT '{}',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS brand_profile_history (
    brand_id TEXT NOT NULL REFERENCES brand(id),
    profile_version INTEGER NOT NULL,
    profile JSON NOT NULL,
    saved_at TEXT NOT NULL,
    PRIMARY KEY (brand_id, profile_version)
);
CREATE TABLE IF NOT EXISTS brand_asset (
    id TEXT PRIMARY KEY,
    brand_id TEXT NOT NULL REFERENCES brand(id),
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    license_note TEXT
);
CREATE TABLE IF NOT EXISTS campaign (
    id TEXT PRIMARY KEY,
    brand_id TEXT NOT NULL REFERENCES brand(id),
    brief JSON NOT NULL,
    language TEXT,
    platform TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS job (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaign(id),
    idempotency_key TEXT NOT NULL UNIQUE,
    fingerprint TEXT,
    brand_snapshot JSON,
    settings_version TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    needs TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    steps_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS task (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES job(id),
    deliverable_id TEXT,
    type TEXT NOT NULL,
    lane TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_until TEXT,
    run_after TEXT,
    worker_id TEXT,
    input JSON NOT NULL DEFAULT '{}',
    output JSON,
    error TEXT,
    error_kind TEXT,
    created_at TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS task_claim ON task(status, lane, run_after);
CREATE TABLE IF NOT EXISTS task_dependency (
    task_id TEXT NOT NULL REFERENCES task(id),
    depends_on_id TEXT NOT NULL REFERENCES task(id),
    PRIMARY KEY (task_id, depends_on_id)
);
CREATE TABLE IF NOT EXISTS deliverable (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES job(id),
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    spec JSON NOT NULL DEFAULT '{}',
    qc_report JSON,
    flags JSON NOT NULL DEFAULT '[]',
    fallback_notes JSON NOT NULL DEFAULT '[]',
    regen_count INTEGER NOT NULL DEFAULT 0,
    layout JSON,
    background JSON,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS asset (
    id TEXT PRIMARY KEY,
    deliverable_id TEXT NOT NULL REFERENCES deliverable(id),
    path TEXT NOT NULL,
    mime TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration_s REAL,
    sha256 TEXT,
    platform TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS review_event (
    id TEXT PRIMARY KEY,
    deliverable_id TEXT NOT NULL REFERENCES deliverable(id),
    action TEXT NOT NULL,
    note TEXT,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_call (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    provider TEXT NOT NULL,
    model_version TEXT,
    prompt_version TEXT,
    tokens_in INTEGER,
    tokens_out INTEGER,
    prompt_ref TEXT,
    outcome TEXT NOT NULL,
    latency_ms INTEGER,
    units_used REAL NOT NULL DEFAULT 0,
    detail TEXT,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS provider_call_at ON provider_call(provider, at);
CREATE TABLE IF NOT EXISTS guardrail_event (
    id TEXT PRIMARY KEY,
    job_id TEXT,
    task_id TEXT,
    deliverable_id TEXT,
    checkpoint TEXT NOT NULL,
    rule TEXT NOT NULL,
    result TEXT NOT NULL,
    evidence JSON,
    override_reason TEXT,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback_note (
    id TEXT PRIMARY KEY,
    brand_id TEXT NOT NULL REFERENCES brand(id),
    review_event_id TEXT,
    language TEXT,
    platform TEXT,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS setting (
    key TEXT PRIMARY KEY,
    value JSON,
    previous JSON,
    changed_by TEXT,
    changed_at TEXT
);
CREATE TABLE IF NOT EXISTS setting_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    value JSON,
    previous JSON,
    changed_by TEXT,
    changed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES job(id),
    type TEXT NOT NULL,
    data JSON,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS job_event_job ON job_event(job_id, id);
