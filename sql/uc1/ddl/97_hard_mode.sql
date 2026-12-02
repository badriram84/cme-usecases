-- Hard mode: truth source, decoy truth table, and suite columns on eval_results. ALTER / CREATE only; nothing is dropped.
-- Rules never read these tables (a pytest checks sql/uc1/transform and sql/uc1/rules). Placeholders ${catalog} and ${schema}.

ALTER TABLE ${catalog}.${schema}.truth_planted_gaps ADD COLUMNS (source STRING COMMENT 'planted (generator put it there) or noise (normal noise alone crosses a threshold; reported, not a planted gap)');

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_decoys_planted (
  decoy_id STRING COMMENT 'Decoy id',
  order_line_id STRING COMMENT 'Order line the decoy is on',
  invoice_period DATE COMMENT 'First day of the invoice month',
  looks_like_code STRING COMMENT 'The gap code it resembles',
  why_legit STRING COMMENT 'Why it is legitimate (the evidence is in the source data)'
) USING DELTA
COMMENT 'Legitimate look-alikes planted by the generator; scored only in the decoy suite, never as gap false positives.';

ALTER TABLE ${catalog}.${schema}.eval_results ADD COLUMNS (
  mode STRING COMMENT 'clean or hard',
  suite STRING COMMENT 'gaps, size_band, decoys, noise or confidence',
  segment STRING COMMENT 'Size band, confidence band or looks_like_code for the suite; null for gaps',
  truth_source STRING COMMENT 'planted or noise (gaps suite)');
