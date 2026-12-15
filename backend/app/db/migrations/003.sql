ALTER TABLE campaigns ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1));

CREATE TABLE fact_reviews (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    field TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    candidate_scope TEXT NOT NULL,
    source_revision_id INTEGER NOT NULL REFERENCES source_revisions(id),
    value TEXT NOT NULL,
    unit TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX fact_reviews_campaign_field ON fact_reviews(campaign_id, field, id DESC);

CREATE TABLE drafts (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    channel TEXT NOT NULL,
    current_revision_id INTEGER,
    state TEXT NOT NULL DEFAULT 'writing' CHECK (state IN ('writing', 'review_needed', 'reviewed', 'exported')),
    review_note TEXT NOT NULL DEFAULT '',
    review_on TEXT,
    exported_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (id, current_revision_id) REFERENCES draft_revisions(draft_id, id)
);

CREATE TABLE draft_revisions (
    id INTEGER PRIMARY KEY,
    draft_id TEXT NOT NULL REFERENCES drafts(id),
    version INTEGER NOT NULL,
    template_version INTEGER NOT NULL,
    fields TEXT NOT NULL,
    rules TEXT NOT NULL,
    citations TEXT NOT NULL,
    reused_from INTEGER REFERENCES draft_revisions(id),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (draft_id, id), UNIQUE (draft_id, version)
);
CREATE INDEX drafts_campaign ON drafts(campaign_id);

CREATE TABLE publication_records (
    id INTEGER PRIMARY KEY,
    draft_id TEXT NOT NULL REFERENCES drafts(id),
    revision_id INTEGER NOT NULL REFERENCES draft_revisions(id),
    outcome TEXT NOT NULL CHECK (outcome IN ('posted', 'failed')),
    publication_url TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    note TEXT NOT NULL
);

CREATE TABLE generation_requests (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    draft_id TEXT REFERENCES drafts(id),
    base_revision_id INTEGER REFERENCES draft_revisions(id),
    purpose TEXT NOT NULL CHECK (purpose IN ('draft', 'question')),
    provider TEXT NOT NULL CHECK (provider IN ('local', 'demo')),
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
    applied_revision_id INTEGER REFERENCES draft_revisions(id)
);
CREATE INDEX generation_requests_queue ON generation_requests(status, created_at);
