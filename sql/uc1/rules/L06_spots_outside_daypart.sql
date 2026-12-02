-- L6: spots aired outside the booked daypart (aired spots whose daypart_aired differs from daypart_booked). Gap = those spots at the contract rate.
-- No daypart band exists, so the band uses the billed_vs_billable tiers on the off-daypart share of the line-month's value.
-- Placeholders: ${catalog}, ${schema}, ${billed_green_max_pct}, ${billed_green_abs_max}, ${billed_amber_max_pct}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L6';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L6-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L6',
       CAST(ROUND(gap, 2) AS DECIMAL(18,2)),
       to_json(named_struct('off_daypart_spots', off_daypart_spots, 'served_spots', served_units, 'share_pct', ROUND(pct, 3),
                            'net_unit', net_unit)),
       CASE WHEN pct <= ${billed_amber_max_pct} THEN 'amber' ELSE 'red' END,
       0.9, current_timestamp()
FROM (
  SELECT *, gap * 100 / NULLIF(served_units * net_unit, 0) AS pct
  FROM (SELECT *, off_daypart_spots * net_unit AS gap FROM l_parts WHERE channel = 'linear' AND off_daypart_spots > 0)
)
WHERE pct > ${billed_green_max_pct} AND gap > ${billed_green_abs_max};
