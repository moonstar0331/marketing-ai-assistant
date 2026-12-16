ALTER TABLE campaigns ADD COLUMN deleted_at TEXT;
ALTER TABLE documents ADD COLUMN deleted_at TEXT;
ALTER TABLE drafts ADD COLUMN deleted_at TEXT;
