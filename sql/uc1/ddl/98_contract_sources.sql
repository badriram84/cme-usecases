-- Contract source tables for the hard-mode decoys. CREATE / ALTER only; nothing is dropped.
-- Rules read these generic signals (amendments, waivers, credit memos, makegood windows, vendor outages); never the decoy truth.
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_io_amendment (
  order_line_id STRING NOT NULL COMMENT 'Order line the amendment changes',
  effective_date DATE NOT NULL COMMENT 'Date the new term takes effect',
  field STRING NOT NULL COMMENT 'billing_basis, rate or commission',
  old_value STRING COMMENT 'Value before the amendment',
  new_value STRING NOT NULL COMMENT 'Value after the amendment',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA COMMENT 'Silver io_amendment: insertion-order amendments from the order management system.';
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_fee_waiver (
  order_line_id STRING NOT NULL COMMENT 'Order line the waiver covers',
  waiver_type STRING NOT NULL COMMENT 'Fee waived (cancellation)',
  signed_date DATE NOT NULL COMMENT 'Date the waiver was signed',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA COMMENT 'Silver fee_waiver: signed fee waivers.';
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_credit_memo (
  credit_memo_id STRING NOT NULL COMMENT 'Credit memo identifier',
  order_line_id STRING NOT NULL COMMENT 'Order line credited',
  invoice_period DATE NOT NULL COMMENT 'First day of the invoice month the memo relates to',
  credit_date DATE COMMENT 'Date the memo was issued',
  amount DECIMAL(18,2) NOT NULL COMMENT 'Amount credited (positive)',
  reverses_credit_memo_id STRING COMMENT 'Earlier memo this entry reverses (a re-bill)',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA COMMENT 'Silver credit_memo: credit memo register with reversal links.';
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_vendor_outage (
  vendor STRING NOT NULL COMMENT 'Verification vendor',
  start_date DATE NOT NULL COMMENT 'First outage day',
  end_date DATE NOT NULL COMMENT 'Last outage day',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA COMMENT 'Silver vendor_outage: days the third-party verification vendor was down.';
ALTER TABLE ${catalog}.${schema}.silver_makegoods ADD COLUMNS (
  window_end_date DATE COMMENT 'Last day the makegood may run under the contract',
  credit_memo_id STRING COMMENT 'Credit memo that settled the makegood instead of running it');
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_dq_queue (
  check_name STRING COMMENT 'Data-quality check that routed the row here',
  order_line_id STRING COMMENT 'Order line',
  invoice_period DATE COMMENT 'First day of the invoice month',
  detail STRING COMMENT 'What was seen',
  created_at TIMESTAMP COMMENT 'When it was queued'
) USING DELTA COMMENT 'Data-quality queue: rows set aside as source-data problems (for example a vendor outage), not revenue findings.';
