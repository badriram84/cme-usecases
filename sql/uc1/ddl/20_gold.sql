-- UC1 gold layer: revenue ledger, gap findings, and the mapping queue.
-- Money is DECIMAL(18,2). Allowed values (status, band, gap_code) are in column comments and enforced in code,
-- not with CHECK constraints (not supported inside CREATE TABLE). Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_revenue_ledger (
  order_line_id STRING NOT NULL COMMENT 'Order line',
  invoice_period DATE NOT NULL COMMENT 'First day of the invoice month',
  booked_amt DECIMAL(18,2) COMMENT 'Amount the contract says should be earned for the period',
  served_amt DECIMAL(18,2) COMMENT 'Value of what the ad server says was delivered',
  verified_amt DECIMAL(18,2) COMMENT 'Value of what third-party verification confirms',
  billable_amt DECIMAL(18,2) COMMENT 'What should have been billed per contract basis and delivery',
  billed_amt DECIMAL(18,2) COMMENT 'What was actually invoiced',
  paid_amt DECIMAL(18,2) COMMENT 'Cash applied against the invoices',
  gap_amt DECIMAL(18,2) COMMENT 'Revenue gap for the period (billable minus billed, or billed minus paid)',
  gap_code STRING COMMENT 'Primary gap type L1..L14 (L1, L2, ... L14), null when no gap',
  gap_reason STRING COMMENT 'Plain-English reason for the gap',
  confidence DOUBLE COMMENT 'Confidence in the gap, 0 to 1',
  status STRING COMMENT 'open | in_review | approved | dismissed',
  priority_score DOUBLE COMMENT 'Ranking score: amount x confidence x recoverability',
  updated_at TIMESTAMP COMMENT 'Last time the row was recomputed or its status changed'
) USING DELTA
COMMENT 'Gold revenue ledger: one row per order line per invoice month, booked to paid.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_gap_findings (
  finding_id STRING NOT NULL COMMENT 'Unique finding id',
  order_line_id STRING COMMENT 'Order line the finding is about',
  invoice_period DATE COMMENT 'First day of the invoice month',
  gap_code STRING NOT NULL COMMENT 'Gap type L1..L14',
  gap_amt DECIMAL(18,2) COMMENT 'Amount at stake',
  evidence STRING COMMENT 'JSON with the numbers and rows behind the finding',
  band STRING COMMENT 'amber | red | overpaid (green is never a finding)',
  confidence DOUBLE COMMENT 'Confidence, 0 to 1',
  created_at TIMESTAMP COMMENT 'When the finding was created'
) USING DELTA
COMMENT 'Gold gap findings: one row per detected revenue gap with its evidence.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_mapping_queue (
  source STRING NOT NULL COMMENT 'Source feed or template the record came from',
  source_key STRING COMMENT 'Key of the record that could not be mapped',
  reason STRING COMMENT 'Why it could not be mapped',
  created_at TIMESTAMP COMMENT 'When it was queued'
) USING DELTA
COMMENT 'Records that could not be mapped to an order line and need a human decision.';
