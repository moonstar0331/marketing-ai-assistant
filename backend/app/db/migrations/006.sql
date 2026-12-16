ALTER TABLE source_revisions ADD COLUMN external_allowed INTEGER NOT NULL DEFAULT 0 CHECK (external_allowed IN (0, 1));
ALTER TABLE draft_revisions ADD COLUMN external_allowed INTEGER NOT NULL DEFAULT 0 CHECK (external_allowed IN (0, 1));
ALTER TABLE draft_revisions ADD COLUMN external_inputs TEXT;
ALTER TABLE campaigns ADD COLUMN external_memo_sha TEXT;

CREATE TABLE external_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
);
INSERT INTO external_settings VALUES (1, 0);

CREATE TABLE generation_requests_v6 (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    draft_id TEXT REFERENCES drafts(id),
    base_revision_id INTEGER REFERENCES draft_revisions(id),
    purpose TEXT NOT NULL CHECK (purpose IN ('draft', 'question')),
    provider TEXT NOT NULL CHECK (provider IN ('local', 'demo', 'openai')),
    model TEXT NOT NULL,
    prompt_version INTEGER NOT NULL,
    template_version INTEGER,
    context TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('preview', 'queued', 'running', 'succeeded', 'failed', 'cancelled')),
    result TEXT,
    error TEXT,
    usage TEXT,
    elapsed_ms INTEGER,
    created_at TEXT NOT NULL,
    applied_revision_id INTEGER REFERENCES draft_revisions(id),
    external_payload_digest TEXT,
    external_consent_at TEXT,
    external_dispatched_at TEXT
);
INSERT INTO generation_requests_v6 (
    id, campaign_id, draft_id, base_revision_id, purpose, provider, model, prompt_version, template_version,
    context, status, result, error, usage, elapsed_ms, created_at, applied_revision_id
) SELECT id, campaign_id, draft_id, base_revision_id, purpose, provider, model, prompt_version, template_version,
         context, status, result, error, usage, elapsed_ms, created_at, applied_revision_id
  FROM generation_requests;
DROP TABLE generation_requests;
ALTER TABLE generation_requests_v6 RENAME TO generation_requests;
CREATE INDEX generation_requests_queue ON generation_requests(status, created_at);
CREATE INDEX generation_requests_applied ON generation_requests(applied_revision_id) WHERE applied_revision_id IS NOT NULL;
