-- Load the validated standard-set frames (temp views stg_<table>, created by the uc1_generate job)
-- into the silver tables. Money and unit columns are cast to the silver DECIMAL types here, in SQL.
-- Placeholders ${catalog}, ${schema} and ${source_dir} are substituted by the job. Re-runnable (INSERT OVERWRITE).

INSERT OVERWRITE ${catalog}.${schema}.silver_orders
SELECT
  order_id,
  order_line_id,
  advertiser_id,
  advertiser_name,
  agency_id,
  agency_name,
  channel,
  product,
  guarantee_type,
  billing_basis,
  CAST(booked_units AS DECIMAL(18,4)) AS booked_units,
  unit_type,
  CAST(gross_rate AS DECIMAL(18,6)) AS gross_rate,
  rate_type,
  start_date,
  end_date,
  CAST(agency_commission_pct AS DECIMAL(9,6)) AS agency_commission_pct,
  cancellation_notice_days,
  cancelled_date,
  ad_server_line_id,
  '${source_dir}/orders.csv' AS _source_file,
  current_timestamp() AS _ingested_at,
  CAST(billing_cap_pct AS DECIMAL(9,6)) AS billing_cap_pct,  -- the columns from here on were added by ALTER (105), so they are last
  CAST(bonus_units AS DECIMAL(18,4)) AS bonus_units,
  CAST(early_pay_discount_pct AS DECIMAL(9,6)) AS early_pay_discount_pct,
  early_pay_days,
  CAST(payment_tolerance_pct AS DECIMAL(9,6)) AS payment_tolerance_pct,
  cancelled_by
FROM stg_orders;

INSERT OVERWRITE ${catalog}.${schema}.silver_delivery_1p
SELECT
  date,
  ad_server_line_id,
  impressions,
  clicks,
  '${source_dir}/delivery_1p.csv' AS _source_file,
  current_timestamp() AS _ingested_at,
  placement_id  -- added by ALTER (70_add_placement_id.sql), so it is the last physical column
FROM stg_delivery_1p;

INSERT OVERWRITE ${catalog}.${schema}.silver_verification_3p
SELECT
  date,
  ad_server_line_id,
  measured_impressions,
  ivt_impressions,
  viewable_impressions,
  '${source_dir}/verification_3p.csv' AS _source_file,
  current_timestamp() AS _ingested_at,
  vendor,
  file_version
FROM stg_verification_3p;

INSERT OVERWRITE ${catalog}.${schema}.silver_as_run
SELECT
  air_datetime,
  station,
  order_line_id,
  ad_id,
  daypart_booked,
  daypart_aired,
  status,
  CAST(spot_rate AS DECIMAL(18,6)) AS spot_rate,
  '${source_dir}/as_run.csv' AS _source_file,
  current_timestamp() AS _ingested_at
FROM stg_as_run;

INSERT OVERWRITE ${catalog}.${schema}.silver_invoices
SELECT
  invoice_id,
  invoice_line_id,
  order_line_id,
  agency_id,
  period_start,
  period_end,
  CAST(billed_units AS DECIMAL(18,4)) AS billed_units,
  CAST(billed_amount AS DECIMAL(18,2)) AS billed_amount,
  billing_basis_used,
  CAST(rate_used AS DECIMAL(18,6)) AS rate_used,
  CAST(commission_pct_used AS DECIMAL(9,6)) AS commission_pct_used,
  credit_memo_flag,
  '${source_dir}/invoices.csv' AS _source_file,
  current_timestamp() AS _ingested_at,
  invoice_date  -- added by ALTER (105)
FROM stg_invoices;

INSERT OVERWRITE ${catalog}.${schema}.silver_payments
SELECT
  payment_id,
  payment_date,
  payer_id,
  CAST(amount AS DECIMAL(18,2)) AS amount,
  remittance_invoice_id,
  '${source_dir}/payments.csv' AS _source_file,
  current_timestamp() AS _ingested_at,
  CAST(deduction_amount AS DECIMAL(18,2)) AS deduction_amount,  -- added by ALTER (105)
  deduction_reason
FROM stg_payments;

INSERT OVERWRITE ${catalog}.${schema}.silver_makegoods
SELECT
  makegood_id,
  order_line_id,
  CAST(units AS DECIMAL(18,4)) AS units,
  scheduled_date,
  '${source_dir}/makegoods.csv' AS _source_file,
  current_timestamp() AS _ingested_at,
  window_end_date,  -- added by ALTER (98, 99), so they are the last physical columns
  credit_memo_id,
  shortfall_period,
  approved_daypart,  -- added by ALTER (105)
  approval_type,
  approved_date
FROM stg_makegoods;

INSERT OVERWRITE ${catalog}.${schema}.silver_io_amendment
SELECT order_line_id, effective_date, field, old_value, new_value,
  '${source_dir}/io_amendment.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_io_amendment;

INSERT OVERWRITE ${catalog}.${schema}.silver_fee_waiver
SELECT order_line_id, waiver_type, signed_date,
  '${source_dir}/fee_waiver.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_fee_waiver;

INSERT OVERWRITE ${catalog}.${schema}.silver_credit_memo
SELECT credit_memo_id, order_line_id, invoice_period, credit_date,
  CAST(amount AS DECIMAL(18,2)) AS amount,
  reverses_credit_memo_id,
  '${source_dir}/credit_memo.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_credit_memo;

INSERT OVERWRITE ${catalog}.${schema}.silver_vendor_outage
SELECT vendor, start_date, end_date,
  '${source_dir}/vendor_outage.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_vendor_outage;

INSERT OVERWRITE ${catalog}.${schema}.truth_planted_gaps
SELECT
  order_line_id,
  CAST(invoice_period AS DATE) AS invoice_period,
  gap_code,
  CAST(expected_gap_amt AS DECIMAL(18,2)) AS expected_gap_amt,
  description,
  COALESCE(source, 'planted') AS source,
  invoice_id
FROM stg_truth;

INSERT OVERWRITE ${catalog}.${schema}.truth_decoys_planted
SELECT decoy_id, order_line_id, CAST(invoice_period AS DATE), looks_like_code, why_legit, holdout FROM stg_decoys;
