-- L12: invoice line with a missing or wrong order reference (the unmatched invoice lines in silver_mapping_queue).
-- Attribution by elimination, exact keys only: the order comes from the other matched lines of the same invoice (else from the
-- reference text when it starts with a real order id); the candidate lines are that order's lines in the invoice month with no matched usage
-- invoice line. One candidate whose contract amount equals the invoiced amount wins (confidence 0.95); else a single remaining
-- candidate (0.8); else the finding is written without an order line (0.5). Band is red: the whole invoiced amount is unattributed.
-- inferred_match is true when the order line was picked by elimination (a line id was chosen), so the review queue can show it.
-- Placeholders: ${catalog}, ${schema}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L12';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at, inferred_match)
WITH u AS (
  SELECT invoice_id, invoice_line_id, ref_order_line_id, match_status, trunc(period_start, 'MM') AS ms, billed_amount
  FROM m_invoice_lines WHERE match_status <> 'matched' AND billed_units IS NOT NULL
),
inv_order AS (
  SELECT DISTINCT i.invoice_id, o.order_id
  FROM m_invoice_lines i JOIN ${catalog}.${schema}.silver_orders o ON i.matched_order_line_id = o.order_line_id
  WHERE i.match_status = 'matched'
),
ref_order AS (SELECT DISTINCT order_id FROM ${catalog}.${schema}.silver_orders),
uo AS (
  SELECT u.*, COALESCE(io.order_id, ro.order_id) AS order_id
  FROM u
  LEFT JOIN inv_order io ON u.invoice_id = io.invoice_id
  LEFT JOIN ref_order ro ON regexp_extract(u.ref_order_line_id, '^(.*)-[0-9]+$', 1) = ro.order_id
),
pairs AS (
  SELECT uo.*, p.order_line_id AS cand,
         CASE WHEN p.order_line_id IS NOT NULL AND abs(p.basis_amt - uo.billed_amount) <= 0.01 THEN 1 ELSE 0 END AS amt_ok
  FROM uo LEFT JOIN l_parts p ON p.order_id = uo.order_id AND p.ms = uo.ms AND NOT p.has_usage_invoice
),
agg AS (
  SELECT invoice_id, invoice_line_id, ref_order_line_id, match_status, ms, billed_amount, order_id,
         COUNT(cand) AS n_cand, SUM(amt_ok) AS n_amt,
         MAX(CASE WHEN amt_ok = 1 THEN cand END) AS amt_cand, MAX(cand) AS any_cand
  FROM pairs
  GROUP BY invoice_id, invoice_line_id, ref_order_line_id, match_status, ms, billed_amount, order_id
),
pick AS (
  SELECT *, CASE WHEN n_amt = 1 THEN amt_cand WHEN n_cand = 1 THEN any_cand END AS line_id,
         CASE WHEN n_amt = 1 THEN 0.95 WHEN n_cand = 1 THEN 0.8 ELSE 0.5 END AS conf
  FROM agg
)
SELECT concat('L12-', invoice_line_id), line_id, ms, 'L12',
       CAST(billed_amount AS DECIMAL(18,2)),
       to_json(named_struct('invoice_id', invoice_id, 'invoice_line_id', invoice_line_id, 'reference', ref_order_line_id,
                            'reason', match_status, 'order_id', order_id, 'candidates', n_cand, 'amount_matches', n_amt)),
       'red', conf, current_timestamp(), line_id IS NOT NULL
FROM pick;
