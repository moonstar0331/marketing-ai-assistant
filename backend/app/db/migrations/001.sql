CREATE TABLE browser_tickets (
    digest TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL
);

CREATE TABLE browser_sessions (
    digest TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'partial', 'failed', 'cancelled')),
    created_at INTEGER NOT NULL
);

CREATE TABLE job_units (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    unit_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'completed', 'failed')),
    result TEXT,
    error_code TEXT,
    PRIMARY KEY (job_id, unit_key),
    UNIQUE (job_id, position)
);
