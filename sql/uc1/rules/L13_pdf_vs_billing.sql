-- L13: invoice PDF vs billing system and as-run log. Uses only PDF lines that passed every check (checks_passed). Keys: the PDF invoice_id + order line
-- against silver_invoices (same normalised order-line match as 10_match), and station spots against silver_as_run on order line + air time + spot id.
--   rate: PDF rate differs from rate_used by more than ${doc_rate_tol}; gap = rate difference x billed units (per 1,000 for cpm) x (1 - commission).
--   spots: a station PDF spot with no as-run row; gap = the PDF rate of those spots.
-- Band like L11: percent of the amount at stake over the billed amount (rate) or over the PDF's own listed total (spots).
-- Billing side is netted: credit memo rows cancel the billed rows they reverse; the PDF is compared with what is still billed (re-bills).
-- Placeholders: ${catalog}, ${schema}, ${billed_green_max_pct}, ${billed_green_abs_max}, ${billed_amber_max_pct}, ${doc_rate_tol}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L13';

CREATE OR REPLACE TEMP VIEW l13_parts AS
WITH d AS (
  SELECT l.*, regexp_replace(upper(l.order_line_id), '[^A-Z0-9]', '') AS k
  FROM ${catalog}.${schema}.silver_invoice_doc_lines l WHERE l.checks_passed
), billed AS (
  -- billing position after credits and re-bills (U1-D1): rows with the same invoice, rate, units, amount and month are one position;
  -- each credit memo row cancels one billed row, so a reversed original is dropped and its re-bill stays.
  SELECT i.*,
         SUM(CASE WHEN COALESCE(i.credit_memo_flag, false) THEN -1 ELSE 1 END) OVER (PARTITION BY i.invoice_id, i.rate_used, i.billed_units, i.billed_amount, trunc(i.period_start, 'MM')) AS net_rows,
         row_number() OVER (PARTITION BY i.invoice_id, i.rate_used, i.billed_units, i.billed_amount, trunc(i.period_start, 'MM'), COALESCE(i.credit_memo_flag, false)
                            ORDER BY (i.order_line_id IS NULL), i.invoice_line_id) AS rn
  FROM ${catalog}.${schema}.silver_invoices i
), inv AS (
  SELECT i.invoice_id, o.order_line_id, trunc(i.period_start, 'MM') AS ms, i.rate_used, i.billed_units, i.billed_amount, COALESCE(i.commission_pct_used, 0) AS comm,
         o.rate_type, regexp_replace(upper(o.order_line_id), '[^A-Z0-9]', '') AS k
  FROM billed i
  JOIN ${catalog}.${schema}.silver_orders o ON regexp_replace(upper(i.order_line_id), '[^A-Z0-9]', '') = regexp_replace(upper(o.order_line_id), '[^A-Z0-9]', '')
  WHERE NOT COALESCE(i.credit_memo_flag, false) AND i.rate_used IS NOT NULL AND i.billed_units > 0 AND i.rn <= i.net_rows
), rate AS (
  SELECT inv.order_line_id, inv.ms, 'rate' AS kind, d.doc_file, inv.billed_amount AS base_amt,
         abs(d.rate - inv.rate_used) * (CASE WHEN inv.rate_type = 'cpm' THEN inv.billed_units / 1000 ELSE inv.billed_units END) * (1 - inv.comm / 100) AS gap,
         d.rate AS pdf_rate, inv.rate_used AS billing_rate, CAST(NULL AS BIGINT) AS unmatched_spots, max(d.source_text) AS pdf_source, max(d.invoice_id) AS invoice_id
  FROM d JOIN inv ON d.invoice_id = inv.invoice_id AND d.k = inv.k
  WHERE abs(d.rate - inv.rate_used) > ${doc_rate_tol}
  GROUP BY inv.order_line_id, inv.ms, d.doc_file, inv.billed_amount, d.rate, inv.rate_used, inv.billed_units, inv.rate_type, inv.comm
), spots AS (
  SELECT inv.order_line_id, inv.ms, d.doc_file, d.invoice_id, SUM(d.amount) OVER (PARTITION BY d.doc_file) AS base_amt, d.amount AS gap, d.source_text, d.spot_id
  FROM d JOIN inv ON d.invoice_id = inv.invoice_id AND d.k = inv.k
  WHERE d.air_ts IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM ${catalog}.${schema}.silver_as_run a
                    WHERE regexp_replace(upper(a.order_line_id), '[^A-Z0-9]', '') = d.k AND a.air_datetime = d.air_ts AND a.ad_id = d.spot_id)
), parts AS (
  SELECT order_line_id, ms, kind, doc_file, invoice_id, base_amt, gap, pdf_rate, billing_rate, unmatched_spots, pdf_source FROM rate
  UNION ALL
  SELECT order_line_id, ms, 'spots', doc_file, max(invoice_id), MAX(base_amt), SUM(gap), CAST(NULL AS DECIMAL(18,6)), CAST(NULL AS DECIMAL(18,6)), COUNT(*), MAX(source_text)
  FROM spots GROUP BY order_line_id, ms, doc_file
)
SELECT order_line_id, ms, SUM(gap) AS gap, MAX(base_amt) AS base_amt, SUM(gap) * 100 / NULLIF(MAX(base_amt), 0) AS pct,
       to_json(named_struct('kind', array_join(collect_list(kind), '+'), 'doc_file', MAX(doc_file), 'invoice_id', MAX(invoice_id), 'pdf_rate', MAX(pdf_rate),
                            'rate_used', MAX(billing_rate), 'unmatched_spots', MAX(unmatched_spots), 'pdf_source', MAX(pdf_source))) AS evidence_parts
FROM parts GROUP BY order_line_id, ms;

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L13-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L13',
       CAST(ROUND(gap, 2) AS DECIMAL(18,2)), evidence_parts,
       CASE WHEN pct <= ${billed_amber_max_pct} THEN 'amber' ELSE 'red' END, 0.9, current_timestamp()
FROM l13_parts
WHERE pct > ${billed_green_max_pct} AND gap > ${billed_green_abs_max};
