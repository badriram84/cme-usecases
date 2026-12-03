-- Payment findings (overpaid, underpaid) are keyed by invoice_id in both truth and engine. ALTER only; nothing is dropped.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.
ALTER TABLE ${catalog}.${schema}.truth_planted_gaps ADD COLUMNS (invoice_id STRING COMMENT 'Invoice the planted payment gap (overpaid, underpaid) is on; null for other codes');
ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD COLUMNS (invoice_id STRING COMMENT 'Invoice the payment finding (overpaid, underpaid) is on; null for other codes');
