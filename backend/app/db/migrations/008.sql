CREATE TABLE gpt_threads (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    campaign_id TEXT REFERENCES campaigns(id) ON DELETE SET NULL,
    imported_id TEXT UNIQUE,
    project TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE gpt_messages (
    id INTEGER PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES gpt_threads(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source_ids TEXT NOT NULL DEFAULT '[]',
    model TEXT,
    phase TEXT CHECK (phase IN ('final_answer')),
    created_at TEXT NOT NULL
);

CREATE INDEX gpt_messages_thread ON gpt_messages(thread_id, id);

CREATE TABLE gpt_links (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    UNIQUE (campaign_id, url)
);
