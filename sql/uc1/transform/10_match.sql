-- 10_match: exact-key mapping of order_line_id <-> ad_server_line_id <-> invoice lines. No fuzzy matching.
-- Records that do not map go to silver_mapping_queue with a reason. Placeholders ${catalog} and ${schema} are
-- substituted by the uc1_build job. Statements run in one Spark session: later files read the temp views made here.

-- Invoice lines with their order match. sgn_amount / sgn_units turn credit memos negative.
CREATE OR REPLACE TEMP VIEW m_invoice_lines AS
SELECT
  i.invoice_id,
  i.invoice_line_id,
  i.order_line_id AS ref_order_line_id,
  o.order_line_id AS matched_order_line_id,
  CASE WHEN i.order_line_id IS NULL OR trim(i.order_line_id) = '' THEN 'no_reference'
       WHEN o.order_line_id IS NULL THEN 'reference_not_in_orders'
       ELSE 'matched' END AS match_status,
  i.period_start,
  i.period_end,
  i.billed_units,
  i.billed_amount,
  i.billing_basis_used,
  i.rate_used,
  i.commission_pct_used,
  COALESCE(i.credit_memo_flag, false) AS credit_memo_flag,
  CASE WHEN COALESCE(i.credit_memo_flag, false) THEN -abs(i.billed_amount) ELSE i.billed_amount END AS sgn_amount,
  CASE WHEN COALESCE(i.credit_memo_flag, false) THEN -abs(i.billed_units) ELSE i.billed_units END AS sgn_units
FROM ${catalog}.${schema}.silver_invoices i
LEFT JOIN ${catalog}.${schema}.silver_orders o ON i.order_line_id = o.order_line_id;

DELETE FROM ${catalog}.${schema}.silver_mapping_queue
WHERE source IN ('invoices', 'delivery_1p', 'verification_3p', 'as_run', 'makegoods', 'payments', 'orders');

INSERT INTO ${catalog}.${schema}.silver_mapping_queue (source, source_key, reason, created_at)
SELECT 'invoices', invoice_line_id,
       CASE match_status WHEN 'no_reference' THEN 'invoice line has no order_line_id'
            ELSE concat('order_line_id ', ref_order_line_id, ' not found in orders') END,
       current_timestamp()
FROM m_invoice_lines WHERE match_status <> 'matched'
UNION ALL
SELECT 'delivery_1p', ad_server_line_id, 'ad_server_line_id not found in orders', current_timestamp()
FROM (SELECT DISTINCT d.ad_server_line_id FROM ${catalog}.${schema}.silver_delivery_1p d
      LEFT JOIN ${catalog}.${schema}.silver_orders o ON d.ad_server_line_id = o.ad_server_line_id
      WHERE o.order_line_id IS NULL)
UNION ALL
SELECT 'verification_3p', ad_server_line_id, 'ad_server_line_id not found in orders', current_timestamp()
FROM (SELECT DISTINCT v.ad_server_line_id FROM ${catalog}.${schema}.silver_verification_3p v
      LEFT JOIN ${catalog}.${schema}.silver_orders o ON v.ad_server_line_id = o.ad_server_line_id
      WHERE o.order_line_id IS NULL)
UNION ALL
SELECT 'as_run', order_line_id, 'order_line_id not found in orders', current_timestamp()
FROM (SELECT DISTINCT a.order_line_id FROM ${catalog}.${schema}.silver_as_run a
      LEFT JOIN ${catalog}.${schema}.silver_orders o ON a.order_line_id = o.order_line_id
      WHERE o.order_line_id IS NULL)
UNION ALL
SELECT 'makegoods', makegood_id, 'order_line_id not found in orders', current_timestamp()
FROM ${catalog}.${schema}.silver_makegoods g
WHERE NOT EXISTS (SELECT 1 FROM ${catalog}.${schema}.silver_orders o WHERE o.order_line_id = g.order_line_id)
UNION ALL
SELECT 'payments', payment_id,
       CASE WHEN remittance_invoice_id IS NULL THEN 'payment has no remittance invoice id (unapplied)'
            ELSE concat('remittance invoice ', remittance_invoice_id, ' not found') END,
       current_timestamp()
FROM ${catalog}.${schema}.silver_payments p
WHERE NOT EXISTS (SELECT 1 FROM ${catalog}.${schema}.silver_invoices i WHERE i.invoice_id = p.remittance_invoice_id)
UNION ALL
SELECT 'orders', order_line_id, 'digital line has no ad_server_line_id', current_timestamp()
FROM ${catalog}.${schema}.silver_orders
WHERE channel <> 'linear' AND ad_server_line_id IS NULL;
