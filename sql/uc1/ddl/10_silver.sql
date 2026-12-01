-- UC1 silver layer: one table per intake template (typed, validated rows).
-- Generated from src/uc1_ad_revenue/templates/*.yaml; amounts are DECIMAL(18,2), unit rates DECIMAL(18,6),
-- units DECIMAL(18,4), percents DECIMAL(9,6). _source_file / _ingested_at carry lineage.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_orders (
  order_id STRING NOT NULL COMMENT 'Order (insertion order) identifier',
  order_line_id STRING NOT NULL COMMENT 'One line of an order; the key used across the ledger',
  advertiser_id STRING NOT NULL COMMENT 'Advertiser identifier',
  advertiser_name STRING COMMENT 'Advertiser name',
  agency_id STRING COMMENT 'Buying agency identifier (blank for direct deals)',
  agency_name STRING COMMENT 'Buying agency name',
  channel STRING NOT NULL COMMENT 'Sales channel',
  product STRING COMMENT 'Product or package sold',
  guarantee_type STRING NOT NULL COMMENT 'Whether delivery is guaranteed',
  billing_basis STRING NOT NULL COMMENT 'Which count the invoice is based on: first-party, third-party, or a fixed currency amount',
  booked_units DECIMAL(18,4) NOT NULL COMMENT 'Units booked (fractional for GRPs)',
  unit_type STRING NOT NULL COMMENT 'What booked_units counts',
  net_rate DECIMAL(18,6) NOT NULL COMMENT 'Net rate as defined by rate_type',
  rate_type STRING NOT NULL COMMENT 'cpm = per thousand impressions, unit = per spot or impression, cpp = per rating point',
  start_date DATE NOT NULL COMMENT 'Flight start',
  end_date DATE NOT NULL COMMENT 'Flight end',
  agency_commission_pct DECIMAL(9,6) COMMENT 'Agency commission as a percent of gross',
  cancellation_notice_days BIGINT COMMENT 'Days of notice required to cancel without penalty',
  cancelled_date DATE COMMENT 'Date the line was cancelled (blank if live)',
  ad_server_line_id STRING COMMENT 'Matching line id in the ad server (blank for linear)',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver orders: validated rows from the order management / sales system.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_delivery_1p (
  date DATE NOT NULL COMMENT 'Delivery day',
  ad_server_line_id STRING NOT NULL COMMENT 'Ad server line id',
  impressions BIGINT NOT NULL COMMENT 'Impressions the ad server counted',
  clicks BIGINT COMMENT 'Clicks counted',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver delivery_1p: validated rows from the ad server (first-party delivery).';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_verification_3p (
  date DATE NOT NULL COMMENT 'Measurement day',
  ad_server_line_id STRING NOT NULL COMMENT 'Ad server line id the vendor tagged',
  measured_impressions BIGINT NOT NULL COMMENT 'Impressions the vendor measured',
  ivt_impressions BIGINT COMMENT 'Impressions flagged as invalid traffic',
  viewable_impressions BIGINT COMMENT 'Impressions measured as viewable',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver verification_3p: validated rows from the third-party verification vendor.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_as_run (
  air_datetime TIMESTAMP NOT NULL COMMENT 'When the spot aired',
  station STRING NOT NULL COMMENT 'Station or network that aired it',
  order_line_id STRING NOT NULL COMMENT 'Order line the spot belongs to',
  ad_id STRING COMMENT 'Creative or copy id',
  daypart_booked STRING COMMENT 'Daypart the order bought',
  daypart_aired STRING COMMENT 'Daypart it actually aired in',
  status STRING NOT NULL COMMENT 'Airing outcome',
  spot_rate DECIMAL(18,6) COMMENT 'Rate charged for this spot',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver as_run: validated rows from the linear traffic / automation system (as-run logs).';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_invoices (
  invoice_id STRING NOT NULL COMMENT 'Invoice number',
  invoice_line_id STRING NOT NULL COMMENT 'Line within the invoice',
  order_line_id STRING COMMENT 'Order line billed (blank if billing could not be matched)',
  agency_id STRING COMMENT 'Agency billed',
  period_start DATE NOT NULL COMMENT 'Billing period start',
  period_end DATE NOT NULL COMMENT 'Billing period end',
  billed_units DECIMAL(18,4) COMMENT 'Units billed',
  billed_amount DECIMAL(18,2) NOT NULL COMMENT 'Amount billed in USD',
  billing_basis_used STRING COMMENT 'Basis the billing system actually used',
  rate_used DECIMAL(18,6) COMMENT 'Rate the billing system applied',
  commission_pct_used DECIMAL(9,6) COMMENT 'Agency commission percent applied',
  credit_memo_flag BOOLEAN COMMENT 'True if this line is a credit memo',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver invoices: validated rows from the billing system.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_payments (
  payment_id STRING NOT NULL COMMENT 'Payment identifier',
  payment_date DATE NOT NULL COMMENT 'Date cash was received',
  payer_id STRING COMMENT 'Agency or advertiser that paid',
  amount DECIMAL(18,2) NOT NULL COMMENT 'Amount received in USD',
  remittance_invoice_id STRING COMMENT 'Invoice the remittance says it pays (blank if unapplied)',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver payments: validated rows from the cash application / accounts receivable.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_makegoods (
  makegood_id STRING NOT NULL COMMENT 'Makegood identifier',
  order_line_id STRING NOT NULL COMMENT 'Order line being made good',
  units DECIMAL(18,4) NOT NULL COMMENT 'Units owed as makegood',
  scheduled_date DATE COMMENT 'Date the makegood is scheduled to run',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver makegoods: validated rows from the traffic system (makegood schedule).';
