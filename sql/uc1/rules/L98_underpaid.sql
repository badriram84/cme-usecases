-- underpaid: cash applied to an invoice is below the invoice total by more than tolerance (paid_vs_billed band: positive shortfall;
-- amber up to paid_amber_max_pct, red above). Differences within the dollar tolerance (billed_green_abs_max) are rounding, not findings.
-- Checked per invoice and attributed to the invoice's largest matched usage line. Unlike overpaid it is recoverable (aged like any gap).
-- gap_code is 'underpaid' (allowed by sql/uc1/ddl/96_underpaid_and_inferred_match.sql).
-- Placeholders: ${catalog}, ${schema}, ${paid_amber_max_pct}, ${billed_green_abs_max}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'underpaid';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at, inferred_match)
WITH inv AS (
  SELECT invoice_id, SUM(sgn_amount) AS billed, MIN(trunc(period_start, 'MM')) AS ms
  FROM m_invoice_lines GROUP BY invoice_id
),
paid AS (
  SELECT remittance_invoice_id AS invoice_id, SUM(amount) AS paid, COUNT(*) AS n_payments
  FROM ${catalog}.${schema}.silver_payments GROUP BY remittance_invoice_id
),
anchor AS (
  SELECT invoice_id, matched_order_line_id,
         ROW_NUMBER() OVER (PARTITION BY invoice_id ORDER BY billed_amount DESC, invoice_line_id) AS rn
  FROM m_invoice_lines WHERE match_status = 'matched' AND billed_units IS NOT NULL
)
SELECT concat('UNDERPAID-', inv.invoice_id), a.matched_order_line_id, inv.ms, 'underpaid',
       CAST(inv.billed - p.paid AS DECIMAL(18,2)),
       to_json(named_struct('invoice_id', inv.invoice_id, 'billed', inv.billed, 'paid', p.paid, 'payments', p.n_payments,
                            'shortfall_pct', ROUND((inv.billed - p.paid) * 100 / inv.billed, 3))),
       CASE WHEN (inv.billed - p.paid) * 100 / inv.billed <= ${paid_amber_max_pct} THEN 'amber' ELSE 'red' END,
       0.95, current_timestamp(), false
FROM inv
JOIN paid p ON inv.invoice_id = p.invoice_id
LEFT JOIN anchor a ON inv.invoice_id = a.invoice_id AND a.rn = 1
WHERE inv.billed > 0 AND inv.billed - p.paid > ${billed_green_abs_max};
