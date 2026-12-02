-- Scoring results: one row per code (plus ALL) per uc1_score run. recall and precision are fractions from 0 to 1.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.eval_results (
  run_ts TIMESTAMP NOT NULL COMMENT 'When the scoring run happened',
  code STRING NOT NULL COMMENT 'Gap code (L1, L2, ... overpaid) or ALL for the overall row',
  planted BIGINT COMMENT 'Gaps planted in the truth table',
  found BIGINT COMMENT 'Findings written by the rules (de-duplicated on line, month and code)',
  true_positives BIGINT COMMENT 'Findings that match a planted gap on line, month and code',
  recall DECIMAL(9,6) COMMENT 'true_positives / planted, 0 to 1',
  precision DECIMAL(9,6) COMMENT 'true_positives / found, 0 to 1',
  amount_planted DECIMAL(18,2) COMMENT 'Sum of planted gap amounts',
  amount_found DECIMAL(18,2) COMMENT 'Sum of finding amounts on true positives'
) USING DELTA
COMMENT 'UC1 detector scores against the planted gaps (core.eval).';
