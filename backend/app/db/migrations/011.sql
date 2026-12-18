ALTER TABLE campaigns ADD COLUMN ads_enabled INTEGER NOT NULL DEFAULT 0 CHECK (ads_enabled IN (0, 1));

UPDATE campaigns SET ads_enabled = 1
WHERE quick = 0 AND id IN (SELECT campaign_id FROM ad_imports);
