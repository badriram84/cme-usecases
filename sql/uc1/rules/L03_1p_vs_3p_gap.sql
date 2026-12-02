-- L3: first-party vs third-party gap over 10%. Metric: (1p - 3p) / 1p x 100 (p1_vs_p3 band); only the red band (over the amber max) is this code.
-- Direction: only when the first-party count is the higher one. When the third-party count is higher and controls billing, there is no revenue at risk.
-- Vendor outage: when part of the month falls inside a vendor outage, the gap is judged on the days outside it; a gap that exists only because of
-- the outage goes to silver_dq_queue (a source-data problem), not to findings.
-- Confidence is medium (0.6) when the gap is within 10% of the threshold (near-threshold), else high (0.9).
-- Placeholders: ${catalog}, ${schema}, ${p1p3_amber_max}.
DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L3';
CREATE OR REPLACE TEMP VIEW r_l3 AS
SELECT *, (served_units - measured_units) * 100 / NULLIF(served_units, 0) AS pct,
       (served_ex_outage - measured_ex_outage) * 100 / NULLIF(served_ex_outage, 0) AS pct_ex
FROM l_parts
WHERE channel <> 'linear' AND served_units IS NOT NULL AND measured_units IS NOT NULL;
INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L3-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L3',
       CAST(ROUND((served_units - measured_units) * net_unit, 2) AS DECIMAL(18,2)),
       to_json(named_struct('first_party_units', served_units, 'third_party_units', measured_units,
                            'gap_pct', ROUND(pct, 3), 'billing_basis', billing_basis, 'net_unit', net_unit,
                            'outage_days', outage_days)),
       'red', CASE WHEN pct <= ${p1p3_amber_max} * 1.1 THEN 0.6 ELSE 0.9 END, current_timestamp()
FROM r_l3
WHERE pct > ${p1p3_amber_max} AND (outage_days = 0 OR pct_ex > ${p1p3_amber_max});
DELETE FROM ${catalog}.${schema}.silver_dq_queue WHERE check_name = 'vendor_outage_3p_gap';
INSERT INTO ${catalog}.${schema}.silver_dq_queue (check_name, order_line_id, invoice_period, detail, created_at)
SELECT 'vendor_outage_3p_gap', order_line_id, ms,
       concat('1P/3P gap ', CAST(ROUND(pct, 2) AS STRING), '% over the month, ', CAST(ROUND(pct_ex, 2) AS STRING),
              '% outside ', CAST(outage_days AS STRING), ' vendor-outage days'), current_timestamp()
FROM r_l3
WHERE pct > ${p1p3_amber_max} AND outage_days > 0 AND NOT (pct_ex > ${p1p3_amber_max});
