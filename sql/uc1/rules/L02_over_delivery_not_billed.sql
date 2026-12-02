-- L2: over-delivery not billed. Delivered (billing-basis count) is above booked and the invoice billed fewer units than delivered.
-- Gap is priced at the contract rate; the band uses the billed_vs_billable tiers on the gap as a share of what was billable.
-- Billable units = delivered, less promised bonus units (delivered free), at most the contract billing cap (percent of booked units).
-- Fixed-amount (currency) lines are skipped. Placeholders: ${catalog}, ${schema}, ${billed_green_max_pct}, ${billed_green_abs_max},
-- ${billed_amber_max_pct}, ${rounding_tolerance_units}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L2';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L2-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L2',
       CAST(ROUND(gap, 2) AS DECIMAL(18,2)),
       to_json(named_struct('booked_units', booked_units, 'delivered_units', basis_units, 'billable_units', billable_units,
                            'billed_units', usage_billed_units, 'billing_basis', billing_basis, 'net_unit', net_unit,
                            'gap_pct', ROUND(pct, 3))),
       CASE WHEN pct <= ${billed_amber_max_pct} THEN 'amber' ELSE 'red' END,
       0.9, current_timestamp()
FROM (
  SELECT *, gap * 100 / NULLIF(billable_units * net_unit, 0) AS pct
  FROM (SELECT *, (billable_units - usage_billed_units) * net_unit AS gap
        FROM (SELECT *, LEAST(basis_units - COALESCE(bonus_units, 0),
                              COALESCE(booked_units * billing_cap_pct / 100, basis_units)) AS billable_units FROM l_parts)
        WHERE has_usage_invoice AND billing_basis IN ('1p', '3p') AND basis_units > booked_units
          AND billable_units - usage_billed_units > ${rounding_tolerance_units})
)
WHERE pct > ${billed_green_max_pct} AND gap > ${billed_green_abs_max};
