-- Evidence rows one case card may cite, read on demand: the invoice lines of the case's order line and the invoices/payments it names.
-- Placeholders ${catalog}, ${schema}, ${order_line_id}, ${invoice_ids} (a quoted, comma-separated list, '' when none).
SELECT 'invoice_line' AS kind, invoice_line_id AS row_id, order_line_id, CAST(trunc(period_start, 'MM') AS STRING) AS invoice_period,
       invoice_id, CAST(billed_amount AS DOUBLE) AS amount
FROM ${catalog}.${schema}.silver_invoices
WHERE order_line_id = '${order_line_id}' OR invoice_id IN (${invoice_ids})
UNION ALL
SELECT 'payment', payment_id, CAST(NULL AS STRING), CAST(NULL AS STRING), remittance_invoice_id, CAST(amount AS DOUBLE)
FROM ${catalog}.${schema}.silver_payments
WHERE remittance_invoice_id IN (${invoice_ids});
