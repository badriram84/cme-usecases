-- Allow gap_code 'overpaid' (paid more than billed) next to L1..L14 on the findings and the ledger.
-- Constraint change only; no data is touched. Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job. Safe to re-run
-- (30_constraints.sql re-adds the narrower versions first when they are missing; this file runs after it and widens them).

ALTER TABLE ${catalog}.${schema}.gold_gap_findings DROP CONSTRAINT IF EXISTS findings_gap_code_ck;

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_gap_code_ck
  CHECK (gap_code RLIKE '^L([1-9]|1[0-4])$' OR gap_code = 'overpaid');

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger DROP CONSTRAINT IF EXISTS ledger_gap_code_ck;

ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger ADD CONSTRAINT ledger_gap_code_ck
  CHECK (gap_code RLIKE '^L([1-9]|1[0-4])$' OR gap_code = 'overpaid');
