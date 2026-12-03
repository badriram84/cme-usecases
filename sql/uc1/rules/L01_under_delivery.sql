-- L1: under-delivery on a guaranteed line with no makegood. Metric: delivered / booked x 100 (delivery_vs_booked band).
-- Delivered is the line's billing-basis count (first party for 1p and linear spots, third party otherwise).
-- A shortfall is not a finding when a makegood is scheduled inside its window (has_makegood) or a standing credit memo already
-- covers it (credited_amt reaches the shortfall value, within the dollar tolerance).
-- Third-party lines whose count is cut well below 1P on vendor-outage days are skipped (incomplete count). Cancelled lines are skipped (a cancelled line is expected to under-deliver). Differences within the rounding tolerance are green.
-- Placeholders: ${catalog}, ${schema}, ${delivery_green_min}, ${delivery_amber_min}, ${rounding_tolerance_units}, ${billed_green_abs_max}, ${p1p3_amber_max}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L1';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L1-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L1',
       CAST(ROUND((booked_units - delivered_units) * net_unit, 2) AS DECIMAL(18,2)),
       to_json(named_struct('booked_units', booked_units, 'delivered_units', delivered_units,
                            'delivery_pct', ROUND(pct, 2), 'billing_basis', billing_basis, 'net_unit', net_unit)),
       CASE WHEN pct >= ${delivery_amber_min} THEN 'amber' ELSE 'red' END,
       0.9, current_timestamp()
FROM (
  SELECT *, delivered_units * 100 / NULLIF(booked_units, 0) AS pct
  FROM (SELECT *, CASE billing_basis WHEN '1p' THEN served_units WHEN '3p' THEN basis_units ELSE measured_units END AS delivered_units
        FROM l_parts
        WHERE guarantee_type = 'guaranteed' AND cancelled_date IS NULL AND NOT has_makegood
          AND NOT (billing_basis = '3p' AND outage_days > 0 AND (served_units - measured_units) * 100 / NULLIF(served_units, 0) > ${p1p3_amber_max}))   -- the 3P count fell far below 1P on vendor-outage days: incomplete, not under-delivery
  WHERE delivered_units IS NOT NULL
)
-- a shortfall of up to one day of average delivery is a day-boundary effect (month-end delivery recorded on the next day), not under-delivery
WHERE pct < ${delivery_green_min} AND booked_units - delivered_units > ${rounding_tolerance_units}
  AND booked_units - delivered_units > booked_total / NULLIF(flight_days, 0)
  AND credited_amt < ROUND((booked_units - delivered_units) * net_unit, 2) - ${billed_green_abs_max};
