-- 30_priority: priority_score = gap_amt x recoverability x confidence, then copy each line-month's top finding onto the ledger.
-- Recoverability is the share of a gap still realistically recoverable by age (config/uc1/tolerance_bands.yaml); age = days from the end
-- of the invoice month to the as-of date (job parameter as_of_date; default = latest payment date in the data). Overpaid is never recoverable: factor 0, recoverable amount 0.
-- Placeholders ${catalog}, ${schema}, ${rec_d1}, ${rec_f1}, ${rec_d2}, ${rec_f2}, ${rec_d3}, ${rec_f3}, ${rec_f4}, ${as_of_date} are substituted by the uc1_build job.

CREATE OR REPLACE VIEW ${catalog}.${schema}.gold_findings_priority AS
SELECT finding_id, order_line_id, invoice_period, gap_code, band, gap_amt, confidence, COALESCE(inferred_match, false) AS inferred_match, age_days, recoverability,
       CAST(ROUND(CAST(gap_amt AS DOUBLE) * recoverability, 2) AS DECIMAL(18,2)) AS recoverable_amt,
       CAST(gap_amt AS DOUBLE) * recoverability * confidence AS priority_score,
       CASE gap_code
         WHEN 'L1' THEN 'Guaranteed line delivered less than booked and no makegood is scheduled'
         WHEN 'L2' THEN 'Delivered more than booked but the invoice billed fewer units than delivered'
         WHEN 'L3' THEN 'First-party and third-party counts differ by more than the allowed percent'
         WHEN 'L4' THEN 'Invoice used the first-party count but the order bills on the third-party count'
         WHEN 'L6' THEN 'Spots aired outside the booked daypart'
         WHEN 'L10' THEN 'Cancelled inside the notice period and the cancellation fee was not billed'
         WHEN 'L11' THEN 'Invoice applied a different rate or commission than the order'
         WHEN 'L12' THEN 'Invoice line has a missing or wrong order reference'
         WHEN 'L13' THEN 'Invoice PDF differs from the billing system (rate) or lists spots missing from the as-run log'
         WHEN 'underpaid' THEN 'Customer paid less than was billed; the shortfall is recoverable'
         WHEN 'overpaid' THEN 'Customer paid more than was billed; not recoverable, refund or credit due'
         ELSE gap_code END AS gap_reason
FROM (
  SELECT x.*,
         CASE WHEN x.band = 'overpaid' THEN 0.0
              WHEN x.age_days < ${rec_d1} THEN ${rec_f1}
              WHEN x.age_days < ${rec_d2} THEN ${rec_f2}
              WHEN x.age_days < ${rec_d3} THEN ${rec_f3}
              ELSE ${rec_f4} END AS recoverability
  FROM (SELECT f.*, datediff(c.as_of, last_day(f.invoice_period)) AS age_days
        FROM ${catalog}.${schema}.gold_gap_findings f
        CROSS JOIN (SELECT CASE WHEN '${as_of_date}' = 'latest' THEN MAX(payment_date) ELSE CAST('${as_of_date}' AS DATE) END AS as_of
                    FROM ${catalog}.${schema}.silver_payments) c) x
);

MERGE INTO ${catalog}.${schema}.gold_revenue_ledger t
USING (
  SELECT * FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY order_line_id, invoice_period
                                 ORDER BY priority_score DESC, gap_amt DESC, gap_code) AS rn
    FROM ${catalog}.${schema}.gold_findings_priority
    WHERE order_line_id IS NOT NULL)
  WHERE rn = 1
) s
ON t.order_line_id = s.order_line_id AND t.invoice_period = s.invoice_period
WHEN MATCHED THEN UPDATE SET
  gap_amt = s.gap_amt,
  gap_code = s.gap_code,
  gap_reason = s.gap_reason,
  confidence = s.confidence,
  status = 'open',
  priority_score = s.priority_score,
  updated_at = current_timestamp();

-- Review queue: findings rolled up to one case per order line + gap code (months listed, amounts summed, top priority).
-- A finding with no order line (unmatched invoice line) stays its own case. Findings themselves are unchanged.
CREATE OR REPLACE VIEW ${catalog}.${schema}.gold_review_cases AS
SELECT case_key,
       MAX(order_line_id) AS order_line_id,
       gap_code,
       COUNT(*) AS n_findings,
       array_join(array_sort(collect_list(date_format(invoice_period, 'yyyy-MM'))), ', ') AS months,
       CAST(SUM(gap_amt) AS DECIMAL(18,2)) AS total_gap_amt,
       CAST(SUM(recoverable_amt) AS DECIMAL(18,2)) AS total_recoverable_amt,
       MAX(priority_score) AS max_priority_score,
       MAX(inferred_match) AS any_inferred_match
FROM (SELECT COALESCE(order_line_id, concat('unmatched:', finding_id)) AS case_key, *
      FROM ${catalog}.${schema}.gold_findings_priority)
GROUP BY case_key, gap_code;
