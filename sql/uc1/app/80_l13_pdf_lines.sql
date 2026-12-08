-- PDF lines (trusted ones only) of one L13 case beside the billing line and the as-run match, rows that disagree first.
-- Placeholders ${catalog}, ${schema}, ${order_line_id}, ${invoice_period} (YYYY-MM-DD, first day of the month), ${rate_tol}.
SELECT d.doc_file, d.line_no, d.source_text, d.spot_id, CAST(d.air_ts AS STRING) AS air_ts, CAST(d.rate AS DOUBLE) AS pdf_rate,
       CAST(i.rate_used AS DOUBLE) AS billing_rate, CAST(i.billed_units AS DOUBLE) AS billing_units, i.invoice_line_id,
       (SELECT COUNT(*) FROM ${catalog}.${schema}.silver_as_run a
        WHERE regexp_replace(upper(a.order_line_id), '[^A-Z0-9]', '') = regexp_replace(upper(d.order_line_id), '[^A-Z0-9]', '')
          AND a.air_datetime = d.air_ts AND a.ad_id = d.spot_id) AS as_run_rows,
       d.air_ts IS NOT NULL AS is_spot
FROM ${catalog}.${schema}.silver_invoice_doc_lines d
JOIN ${catalog}.${schema}.silver_invoices i
  ON i.invoice_id = d.invoice_id AND regexp_replace(upper(i.order_line_id), '[^A-Z0-9]', '') = regexp_replace(upper(d.order_line_id), '[^A-Z0-9]', '')
WHERE d.checks_passed AND regexp_replace(upper(d.order_line_id), '[^A-Z0-9]', '') = regexp_replace(upper('${order_line_id}'), '[^A-Z0-9]', '')
  AND trunc(i.period_start, 'MM') = CAST('${invoice_period}' AS DATE)
ORDER BY (abs(d.rate - i.rate_used) > ${rate_tol} OR (d.air_ts IS NOT NULL AND as_run_rows = 0)) DESC, d.doc_file, d.line_no
LIMIT 40;
