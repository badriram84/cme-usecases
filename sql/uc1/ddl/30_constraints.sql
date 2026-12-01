-- UC1 CHECK constraints, added after the tables exist (not supported inside CREATE TABLE).
-- The uc1_setup job skips quietly any constraint that already exists.
-- Placeholders ${catalog} and ${schema} are substituted by the job.

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger ADD CONSTRAINT ledger_status_ck
  CHECK (status IN ('open', 'in_review', 'approved', 'dismissed'));

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger ADD CONSTRAINT ledger_gap_code_ck
  CHECK (gap_code RLIKE '^L([1-9]|1[0-4])$');

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_gap_code_ck
  CHECK (gap_code RLIKE '^L([1-9]|1[0-4])$');

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_band_ck
  CHECK (band IN ('green', 'amber', 'red'));
