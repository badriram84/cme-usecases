-- Constraint fixes for U1-2. Constraint changes only; no data is touched. Safe to re-run
-- (30_constraints.sql re-adds the original versions first when they are missing; this file runs after it and replaces them).
-- 1. gap_code 'overpaid' (paid more than billed) is allowed next to L1..L14 on the findings and the ledger.
-- 2. Ledger gap_code and status may be null: a row with no gap has neither (a CHECK that evaluates to null counts as a violation).
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.

ALTER TABLE ${catalog}.${schema}.gold_gap_findings DROP CONSTRAINT IF EXISTS findings_gap_code_ck;

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_gap_code_ck
  CHECK (gap_code RLIKE '^L([1-9]|1[0-4])$' OR gap_code = 'overpaid');

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger DROP CONSTRAINT IF EXISTS ledger_gap_code_ck;

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger ADD CONSTRAINT ledger_gap_code_ck
  CHECK (gap_code IS NULL OR gap_code RLIKE '^L([1-9]|1[0-4])$' OR gap_code = 'overpaid');

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger DROP CONSTRAINT IF EXISTS ledger_status_ck;

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger ADD CONSTRAINT ledger_status_ck
  CHECK (status IS NULL OR status IN ('open', 'in_review', 'approved', 'dismissed'));
