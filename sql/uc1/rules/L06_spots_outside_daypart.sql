-- L6: spots aired outside the booked daypart, judged by air hour against the booked daypart's window (config daypart_windows). Gap = those spots at the contract rate.
-- A spot whose label disagrees with the booked daypart but whose air hour is inside the window is a data-quality note (silver_dq_queue), not a finding.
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

DELETE FROM ${catalog}.${schema}.silver_dq_queue WHERE check_name = 'daypart_label_mismatch';
INSERT INTO ${catalog}.${schema}.silver_dq_queue (check_name, order_line_id, invoice_period, detail, created_at)
SELECT 'daypart_label_mismatch', order_line_id, ms,
       concat(CAST(label_mismatch_spots AS INT), ' aired spots carry a daypart label other than the booked one, but their air hour is inside the booked window'),
       current_timestamp()
FROM l_parts WHERE channel = 'linear' AND label_mismatch_spots > 0;
