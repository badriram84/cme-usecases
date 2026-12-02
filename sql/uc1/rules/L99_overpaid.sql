-- overpaid: cash applied to an invoice is more than the invoice total (paid_vs_billed band: shortfall percent below overpaid_if_below).
-- Checked per invoice (payments are applied to invoices) and attributed to the invoice's largest matched usage line. Never recoverable.
-- gap_code is 'overpaid' (allowed by sql/uc1/ddl/90_gap_code_overpaid.sql). Placeholders: ${catalog}, ${schema}, ${paid_overpaid_below}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'overpaid';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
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
SELECT concat('OVERPAID-', inv.invoice_id), a.matched_order_line_id, inv.ms, 'overpaid',
       CAST(p.paid - inv.billed AS DECIMAL(18,2)),
       to_json(named_struct('invoice_id', inv.invoice_id, 'billed', inv.billed, 'paid', p.paid, 'payments', p.n_payments,
                            'shortfall_pct', ROUND((inv.billed - p.paid) * 100 / inv.billed, 3), 'recoverable', 0)),
       'overpaid', 0.95, current_timestamp()
FROM inv
JOIN paid p ON inv.invoice_id = p.invoice_id
LEFT JOIN anchor a ON inv.invoice_id = a.invoice_id AND a.rn = 1
WHERE inv.billed > 0 AND (inv.billed - p.paid) * 100 / inv.billed < ${paid_overpaid_below};
