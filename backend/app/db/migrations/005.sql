ALTER TABLE ad_rows ADD COLUMN account TEXT NOT NULL DEFAULT '';
ALTER TABLE ad_imports ADD COLUMN confirmation TEXT;

UPDATE ad_rows
SET row_key = CASE
    WHEN external_id IS NOT NULL THEN json_array('media', channel, account, external_id)
    ELSE json_array(grain, period_start, period_end, creative, channel, account, currency, conversion_definition)
END;
