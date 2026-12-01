-- Green is never a finding: restrict gold_gap_findings.band to amber | red | overpaid.
-- Constraint change only; no table is dropped and no data is touched.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job. Safe to re-run
-- (earlier files re-add wider versions of this constraint; this file runs last and narrows it).

ALTER TABLE ${catalog}.${schema}.gold_gap_findings DROP CONSTRAINT IF EXISTS findings_band_ck;

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ADD CONSTRAINT findings_band_ck
  CHECK (band IN ('amber', 'red', 'overpaid'));

ALTER TABLE ${catalog}.${schema}.gold_gap_findings ALTER COLUMN band COMMENT 'amber | red | overpaid (green is never a finding)';
