-- L4: invoice used the first-party count although the order's billing_basis is 3p. Gap = first-party minus billable third-party units (measured, or net of IVT per billable_basis_3p) at the contract rate.
-- Only amber or red differences are findings (billed_vs_billable tiers on the gap as a share of the 3p-based amount).
-- Placeholders: ${catalog}, ${schema}, ${billed_green_max_pct}, ${billed_green_abs_max}, ${billed_amber_max_pct}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L4';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L4-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L4',
       CAST(ROUND(gap, 2) AS DECIMAL(18,2)),
       to_json(named_struct('order_basis', billing_basis, 'invoice_basis', basis_used, 'first_party_units', served_units,
                            'third_party_units', basis_units, 'billed_units', usage_billed_units, 'gap_pct', ROUND(pct, 3))),
       CASE WHEN pct <= ${billed_amber_max_pct} THEN 'amber' ELSE 'red' END,
       0.95, current_timestamp()
FROM (
  SELECT *, gap * 100 / NULLIF(basis_units * net_unit, 0) AS pct
  FROM (SELECT *, abs(served_units - basis_units) * net_unit AS gap
        FROM l_parts
        WHERE has_usage_invoice AND billing_basis = '3p' AND basis_used = '1p'
          AND served_units IS NOT NULL AND basis_units IS NOT NULL)
)
WHERE pct > ${billed_green_max_pct} AND gap > ${billed_green_abs_max};
