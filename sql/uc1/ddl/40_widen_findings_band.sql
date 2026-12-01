-- Widen gold_gap_findings.band to allow "overpaid" (paid > billed). Constraint change only; no data is touched.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job. Safe to re-run.

ALTER TABLE ${catalog}.${schema}.gold_gap_findings DROP CONSTRAINT IF EXISTS findings_band_ck;

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_band_ck
  CHECK (band IN ('green', 'amber', 'red', 'overpaid'));
