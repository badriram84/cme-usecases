-- Ground truth for the synthetic data: the gaps planted by the uc1_generate job (for scoring detectors).
-- Synthetic data only. Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_planted_gaps (
  order_line_id STRING COMMENT 'Order line the planted gap is on',
  invoice_period DATE COMMENT 'First day of the invoice month',
  gap_code STRING COMMENT 'L1, L2, L3, L4, L6, L10, L11, L12 or overpaid',
  expected_gap_amt DECIMAL(18,2) COMMENT 'Money at stake (positive), computed by the generator',
  description STRING COMMENT 'What was planted'
) USING DELTA
COMMENT 'Planted gaps from the synthetic data generator; ground truth for detector scoring.';
