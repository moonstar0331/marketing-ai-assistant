CREATE TABLE product_series (
    key TEXT PRIMARY KEY,
    label TEXT NOT NULL
);

CREATE TABLE campaign_series (
    campaign_id TEXT PRIMARY KEY REFERENCES campaigns(id),
    series_key TEXT NOT NULL REFERENCES product_series(key)
);

CREATE TABLE series_guidelines (
    series_key TEXT NOT NULL REFERENCES product_series(key),
    channel TEXT NOT NULL,
    brand TEXT NOT NULL,
    blocked TEXT NOT NULL,
    preference TEXT NOT NULL,
    PRIMARY KEY (series_key, channel)
);

CREATE TABLE approved_copy (
    series_key TEXT NOT NULL REFERENCES product_series(key),
    revision_id INTEGER NOT NULL REFERENCES draft_revisions(id),
    field TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (series_key, revision_id, field)
);
