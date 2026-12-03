-- Evidence rows a card may cite: invoice lines (by order line and month) and payments (by invoice). Placeholders ${catalog}, ${schema}.
SELECT 'invoice_line' AS kind, invoice_line_id AS row_id, order_line_id, CAST(trunc(period_start, 'MM') AS STRING) AS invoice_period,
       invoice_id, CAST(billed_amount AS DOUBLE) AS amount
FROM ${catalog}.${schema}.silver_invoices
UNION ALL
SELECT 'payment', payment_id, CAST(NULL AS STRING), CAST(NULL AS STRING), remittance_invoice_id, CAST(amount AS DOUBLE)
FROM ${catalog}.${schema}.silver_payments;
