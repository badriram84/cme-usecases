-- U1-2.1: allow gap_code 'underpaid' (cash below the invoice total) on findings and the ledger, and add the L12 inferred_match flag.
-- Constraint widening and a new column only; no table is dropped and no data is touched. Safe to re-run.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.

ALTER TABLE ${catalog}.${schema}.gold_gap_findings DROP CONSTRAINT IF EXISTS findings_gap_code_ck;

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_gap_code_ck
  CHECK (gap_code RLIKE '^L([1-9]|1[0-4])$' OR gap_code IN ('overpaid', 'underpaid'));

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger DROP CONSTRAINT IF EXISTS ledger_gap_code_ck;

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger ADD CONSTRAINT ledger_gap_code_ck
  CHECK (gap_code IS NULL OR gap_code RLIKE '^L([1-9]|1[0-4])$' OR gap_code IN ('overpaid', 'underpaid'));

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD COLUMNS
  (inferred_match BOOLEAN COMMENT 'true when the order line was inferred by elimination (L12), so the review queue can show it');

ALTER TABLE ${catalog}.${schema}.gold_gap_findings SET TBLPROPERTIES ('delta.feature.allowColumnDefaults' = 'supported');

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ALTER COLUMN inferred_match SET DEFAULT false;
