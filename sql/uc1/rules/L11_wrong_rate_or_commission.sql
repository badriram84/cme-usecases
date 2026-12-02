-- L11: wrong rate or commission on the invoice. Compares the usage invoice amount with the billed units priced at the contract
-- gross rate and commission (billed_vs_billable band: green within the percent or the dollar tolerance). Gap = absolute difference.
-- Placeholders: ${catalog}, ${schema}, ${billed_green_max_pct}, ${billed_green_abs_max}, ${billed_amber_max_pct}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L11';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L11-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L11',
       CAST(ROUND(gap, 2) AS DECIMAL(18,2)),
       to_json(named_struct('billed_units', usage_billed_units, 'billed_amount', usage_billed_amt,
                            'contract_amount', ROUND(contract_amt, 2), 'gross_rate', gross_rate, 'rate_used', rate_used,
                            'commission_pct', comm, 'commission_pct_used', comm_used, 'gap_pct', ROUND(pct, 3))),
       CASE WHEN pct <= ${billed_amber_max_pct} THEN 'amber' ELSE 'red' END,
       0.95, current_timestamp()
FROM (
  SELECT *, gap * 100 / NULLIF(contract_amt, 0) AS pct
  FROM (SELECT *, abs(usage_billed_amt - contract_amt) AS gap
        FROM (SELECT *, usage_billed_units * net_unit AS contract_amt FROM l_parts WHERE has_usage_invoice))
)
WHERE pct > ${billed_green_max_pct} AND gap > ${billed_green_abs_max};
