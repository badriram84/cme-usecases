-- underpaid: cash applied to an invoice is below the invoice total by more than tolerance (paid_vs_billed band: positive shortfall;
-- amber up to paid_amber_max_pct, red above). Differences within the dollar tolerance (billed_green_abs_max) are rounding, not findings.
-- Checked per invoice and attributed to the invoice's largest matched usage line. Unlike overpaid it is recoverable (aged like any gap).
-- Not a short pay: within the order payment tolerance, equal to the early-payment discount of the payment terms (paid inside the window after
-- the invoice date), or covered by a standing credit memo on the invoice lines. Stated bank-fee deductions count as paid (m_pay_inv).
-- gap_code is 'underpaid' (allowed by sql/uc1/ddl/96_underpaid_and_inferred_match.sql).
-- Placeholders: ${catalog}, ${schema}, ${paid_amber_max_pct}, ${billed_green_abs_max}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'underpaid';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at, inferred_match, invoice_id)
WITH inv AS (
  SELECT invoice_id, SUM(sgn_amount) AS billed, MIN(trunc(period_start, 'MM')) AS ms
  FROM m_invoice_lines GROUP BY invoice_id
),
paid AS (
  SELECT invoice_id, SUM(paid_cash) AS paid, COUNT(*) AS n_payments, MAX(payment_date) AS last_pay
  FROM m_pay_inv GROUP BY invoice_id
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
       0.95, current_timestamp(), false, inv.invoice_id
FROM inv
JOIN paid p ON inv.invoice_id = p.invoice_id
LEFT JOIN anchor a ON inv.invoice_id = a.invoice_id AND a.rn = 1
LEFT JOIN ${catalog}.${schema}.silver_orders o ON a.matched_order_line_id = o.order_line_id
LEFT JOIN (SELECT invoice_id, MIN(invoice_date) AS invoice_date FROM ${catalog}.${schema}.silver_invoices GROUP BY invoice_id) idt ON idt.invoice_id = inv.invoice_id
LEFT JOIN (SELECT l.invoice_id, SUM(c.amount) AS credits
           FROM (SELECT DISTINCT invoice_id, matched_order_line_id, trunc(period_start, 'MM') AS ms FROM m_invoice_lines WHERE match_status = 'matched') l
           JOIN l_credit_active c ON c.order_line_id = l.matched_order_line_id AND c.invoice_period = l.ms GROUP BY l.invoice_id) cr ON cr.invoice_id = inv.invoice_id
WHERE inv.billed > 0 AND inv.billed - p.paid > ${billed_green_abs_max}
  AND NOT ((inv.billed - p.paid) * 100 / inv.billed <= COALESCE(o.payment_tolerance_pct, 0)
           OR (o.early_pay_discount_pct IS NOT NULL AND idt.invoice_date IS NOT NULL AND p.last_pay <= date_add(idt.invoice_date, COALESCE(o.early_pay_days, 0))
               AND abs(inv.billed - p.paid - inv.billed * o.early_pay_discount_pct / 100) <= ${billed_green_abs_max})
           OR inv.billed - p.paid <= COALESCE(cr.credits, 0) + ${billed_green_abs_max});
