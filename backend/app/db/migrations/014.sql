CREATE TABLE agent_runs (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    request_key TEXT NOT NULL,
    input_signature TEXT NOT NULL,
    goal TEXT NOT NULL,
    created_at TEXT NOT NULL,
    cancelled_at TEXT,
    UNIQUE (campaign_id, request_key)
);

CREATE INDEX agent_runs_campaign ON agent_runs(campaign_id, created_at DESC, id);

CREATE TABLE agent_run_steps (
    run_id TEXT NOT NULL REFERENCES agent_runs(id),
    channel TEXT NOT NULL CHECK (channel IN ('press_request', 'banner15', 'banner21')),
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    request_key TEXT NOT NULL,
    generation_request_id TEXT NOT NULL UNIQUE REFERENCES generation_requests(id),
    local_retried_at TEXT,
    PRIMARY KEY (run_id, channel, attempt),
    UNIQUE (run_id, channel, request_key)
);
