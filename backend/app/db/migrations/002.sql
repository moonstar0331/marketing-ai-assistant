CREATE TABLE books (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL UNIQUE
);

CREATE TABLE editions (
    id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES books(id),
    label TEXT NOT NULL,
    release_date TEXT,
    UNIQUE (book_id, label)
);

CREATE TABLE campaigns (
    id TEXT PRIMARY KEY,
    edition_id TEXT NOT NULL REFERENCES editions(id),
    title TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    deadline TEXT,
    created_at TEXT NOT NULL,
    last_opened TEXT
);

CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    title TEXT NOT NULL,
    active_version_id TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (id, active_version_id) REFERENCES document_versions(document_id, id)
);

CREATE TABLE document_versions (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    version INTEGER NOT NULL,
    filename TEXT NOT NULL,
    format TEXT NOT NULL,
    original_sha TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1)),
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id),
    created_at TEXT NOT NULL,
    UNIQUE (document_id, id),
    UNIQUE (document_id, version),
    UNIQUE (document_id, original_sha)
);

CREATE INDEX documents_campaign ON documents(campaign_id);
CREATE INDEX document_versions_sha ON document_versions(original_sha);

CREATE TABLE source_blocks (
    id TEXT PRIMARY KEY,
    version_id TEXT NOT NULL REFERENCES document_versions(id),
    unit_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    current_revision_id INTEGER,
    UNIQUE (version_id, unit_key, position),
    FOREIGN KEY (id, current_revision_id) REFERENCES source_revisions(block_id, id)
);

CREATE TABLE source_revisions (
    id INTEGER PRIMARY KEY,
    block_id TEXT NOT NULL REFERENCES source_blocks(id),
    revision INTEGER NOT NULL,
    text TEXT NOT NULL,
    normalized TEXT NOT NULL,
    locator TEXT NOT NULL,
    method TEXT NOT NULL,
    confidence REAL,
    needs_review INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE (block_id, id),
    UNIQUE (block_id, revision)
);

CREATE VIRTUAL TABLE evidence_fts USING fts5(normalized, tokenize='trigram');

CREATE TABLE embedding_generations (
    id INTEGER PRIMARY KEY,
    model TEXT NOT NULL,
    format_version INTEGER NOT NULL,
    dimensions INTEGER,
    UNIQUE (model, format_version)
);

CREATE TABLE evidence_embeddings (
    generation_id INTEGER NOT NULL REFERENCES embedding_generations(id),
    revision_id INTEGER NOT NULL REFERENCES source_revisions(id),
    vector BLOB NOT NULL,
    PRIMARY KEY (generation_id, revision_id)
);
