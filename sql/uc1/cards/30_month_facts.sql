-- Per-month facts for a multi-month case card: one row per finding (case + code + month), from the ledger. Amounts are the ledger's DECIMAL(18,2)
-- values read as DOUBLE for the card: booked, delivered (ad server value), billed, billable and the finding's gap. Placeholders ${catalog}, ${schema}.
SELECT COALESCE(p.order_line_id, concat('unmatched:', p.finding_id)) AS case_key, p.gap_code, CAST(p.invoice_period AS STRING) AS invoice_period,
       CAST(l.booked_amt AS DOUBLE) AS booked, CAST(l.served_amt AS DOUBLE) AS delivered, CAST(l.billed_amt AS DOUBLE) AS billed,
       CAST(l.billable_amt AS DOUBLE) AS billable, CAST(p.gap_amt AS DOUBLE) AS gap
FROM ${catalog}.${schema}.gold_findings_priority p
LEFT JOIN ${catalog}.${schema}.gold_revenue_ledger l ON l.order_line_id = p.order_line_id AND l.invoice_period = p.invoice_period;
