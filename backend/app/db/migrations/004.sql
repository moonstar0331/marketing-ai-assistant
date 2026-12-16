CREATE TABLE ad_imports (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    filename TEXT NOT NULL,
    file_sha TEXT NOT NULL,
    format TEXT NOT NULL,
    sheet TEXT,
    encoding TEXT,
    delimiter TEXT,
    profile TEXT NOT NULL,
    added INTEGER NOT NULL,
    updated INTEGER NOT NULL,
    duplicates INTEGER NOT NULL,
    conflicts INTEGER NOT NULL,
    errors INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX ad_imports_campaign ON ad_imports(campaign_id, created_at DESC);

CREATE TABLE ad_rows (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    row_key TEXT NOT NULL,
    external_id TEXT,
    grain TEXT NOT NULL CHECK (grain IN ('daily', 'period')),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    creative TEXT NOT NULL,
    channel TEXT NOT NULL,
    currency TEXT NOT NULL,
    conversion_definition TEXT NOT NULL,
    timezone TEXT NOT NULL,
    impressions TEXT,
    clicks TEXT,
    cost TEXT,
    conversions TEXT,
    revenue TEXT,
    import_id TEXT NOT NULL REFERENCES ad_imports(id),
    source_row INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (campaign_id, row_key)
);
CREATE INDEX ad_rows_campaign_period ON ad_rows(campaign_id, period_start, period_end);

CREATE TABLE ad_row_versions (
    id INTEGER PRIMARY KEY,
    row_id INTEGER NOT NULL REFERENCES ad_rows(id),
    import_id TEXT NOT NULL REFERENCES ad_imports(id),
    source_row INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('add', 'update')),
    metrics TEXT NOT NULL,
    raw TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX ad_row_versions_row ON ad_row_versions(row_id, id DESC);

CREATE TABLE ad_overlap_choices (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    cluster_key TEXT NOT NULL,
    basis TEXT NOT NULL CHECK (basis IN ('daily', 'period')),
    keep_rows TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, cluster_key)
);

CREATE TABLE draft_ad_links (
    draft_id TEXT PRIMARY KEY REFERENCES drafts(id),
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    creative TEXT NOT NULL,
    series TEXT NOT NULL,
    current_start TEXT NOT NULL,
    current_end TEXT NOT NULL,
    compare_start TEXT,
    compare_end TEXT,
    snapshot TEXT NOT NULL,
    sources TEXT NOT NULL,
    created_at TEXT NOT NULL
);
