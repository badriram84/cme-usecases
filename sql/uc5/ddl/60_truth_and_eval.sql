-- U5-2: planted truth (synthetic data only) and scoring results. Placeholders ${catalog} and ${schema} are substituted by uc5_setup.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_manifest_errors (
  event_id STRING NOT NULL COMMENT 'Event the error was planted in',
  check_code STRING NOT NULL COMMENT 'M1..M10',
  section STRING COMMENT 'Section (blank when not on a seat)',
  `row` STRING COMMENT 'Row (blank when not on a seat)',
  seat STRING COMMENT 'Seat number (blank when not on a seat)',
  description STRING COMMENT 'What was planted'
) USING DELTA
COMMENT 'Planted manifest errors; the checks are scored against this and never change it.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_pricing_planted (
  event_id STRING NOT NULL COMMENT 'Event',
  section STRING NOT NULL COMMENT 'Section',
  planted STRING NOT NULL COMMENT 'over | under',
  magnitude_pct DECIMAL(9,6) COMMENT 'How far off the price is, percent'
) USING DELTA
COMMENT 'Planted pricing truth: over-priced sections sell slowly with resale below face; under-priced ones sell out early with resale above face.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.eval_results (
  run_ts TIMESTAMP NOT NULL COMMENT 'When the scoring run happened',
  suite STRING NOT NULL COMMENT 'manifest_checks | waterfall',
  code STRING NOT NULL COMMENT 'Check code M1..M10, ALL, or RECONCILE',
  planted BIGINT COMMENT 'Planted errors (checks) or events (waterfall)',
  found BIGINT COMMENT 'Issues found (checks) or events that reconcile (waterfall)',
  true_positives BIGINT COMMENT 'Findings that match a planted error',
  recall DECIMAL(9,6) COMMENT 'true_positives / planted, 0 to 1',
  precision DECIMAL(9,6) COMMENT 'true_positives / found, 0 to 1',
  target_met BOOLEAN COMMENT 'Whether this row meets the target'
) USING DELTA
COMMENT 'UC5 scores against the planted truth (core.eval).';
