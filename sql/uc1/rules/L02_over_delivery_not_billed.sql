-- L2: over-delivery not billed, judged cumulatively over the flight to date (month-end-next-day noise moves units between adjacent
-- months, so a single month can look over- or under-delivered; the flight total cannot).
-- Per line and month t the billable units are LEAST(delivered, booked) + the excess over booked plus bonus, at most the billing cap
-- (booked x cap percent; none = no cap): delivered vs booked + bonus on the billing-basis count. The months are summed over the flight so
-- far (billable_to_date) and compared with the units billed to date; each month is clipped at its own cap and bonus, so noise between months
-- nets out while caps and bonuses stay exact. The uncovered excess = billable_to_date - billed_to_date is the only gap, priced at the
-- contract rate and reported in the month it first appears (the first month that passes the band tiers; later months of the line are not
-- reported again).
-- Only months with a matched usage invoice count (an unmatched or missing invoice is another finding, not over-delivery).
-- Fixed-amount (currency) months are skipped. Placeholders: ${catalog}, ${schema}, ${billed_green_max_pct}, ${billed_green_abs_max},
-- ${billed_amber_max_pct}, ${rounding_tolerance_units}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L2';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L2-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L2',
       CAST(ROUND(gap, 2) AS DECIMAL(18,2)),
       to_json(named_struct('booked_units', booked_units, 'delivered_units', basis_units, 'billable_units', cum_billable,
                            'billed_units', cum_billed, 'basis', 'flight_to_date', 'billing_basis', billing_basis, 'net_unit', net_unit,
                            'gap_pct', ROUND(pct, 3))),
       CASE WHEN pct <= ${billed_amber_max_pct} THEN 'amber' ELSE 'red' END,
       0.9, current_timestamp()
FROM (
  SELECT *, SUM(CASE WHEN flagged THEN 1 ELSE 0 END) OVER (PARTITION BY order_line_id ORDER BY ms
                                                           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS n_prior
  FROM (
    SELECT *, has_usage_invoice AND billing_basis IN ('1p', '3p') AND uncovered > ${rounding_tolerance_units}
              AND pct > ${billed_green_max_pct} AND gap > ${billed_green_abs_max} AS flagged
    FROM (
      SELECT *, uncovered * net_unit AS gap, uncovered * 100 / NULLIF(cum_billable, 0) AS pct
      FROM (SELECT *, cum_billable - cum_billed AS uncovered
            FROM (SELECT *,
                         SUM(CASE WHEN has_usage_invoice THEN
                                  LEAST(LEAST(basis_units, booked_units) + GREATEST(basis_units - booked_units - COALESCE(bonus_units, 0), 0),
                                        COALESCE(booked_units * billing_cap_pct / 100, basis_units)) END) OVER w AS cum_billable,
                         SUM(COALESCE(usage_billed_units, 0)) OVER w AS cum_billed
                  FROM l_parts
                  WINDOW w AS (PARTITION BY order_line_id ORDER BY ms ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW))))))
WHERE flagged AND COALESCE(n_prior, 0) = 0;
