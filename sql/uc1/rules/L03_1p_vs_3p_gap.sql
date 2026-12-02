-- L3: first-party vs third-party gap over 10%. Metric: abs(1p - 3p) / 1p x 100 (p1_vs_p3 band); only the red band (over the amber max) is this code.
-- Confidence is medium (0.6) when the gap is within 10% of the threshold (near-threshold), else high (0.9).
-- Placeholders: ${catalog}, ${schema}, ${p1p3_amber_max}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L3';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L3-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L3',
       CAST(ROUND(abs(served_units - measured_units) * net_unit, 2) AS DECIMAL(18,2)),
       to_json(named_struct('first_party_units', served_units, 'third_party_units', measured_units,
                            'gap_pct', ROUND(pct, 3), 'billing_basis', billing_basis, 'net_unit', net_unit)),
       'red', CASE WHEN pct <= ${p1p3_amber_max} * 1.1 THEN 0.6 ELSE 0.9 END, current_timestamp()
FROM (
  SELECT *, abs(served_units - measured_units) * 100 / NULLIF(served_units, 0) AS pct
  FROM l_parts
  WHERE channel <> 'linear' AND served_units IS NOT NULL AND measured_units IS NOT NULL
)
WHERE pct > ${p1p3_amber_max};
