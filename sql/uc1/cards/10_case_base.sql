-- Case card base: one row per finding with its ledger amounts, order facts and the clause for its rule code. Python rolls findings up to review
-- cases (gold_review_cases) and formats the card. Placeholders ${catalog}, ${schema}. Adds the flight end and the booked daypart (U1-4a.4). Reads gold, silver and ref_clause_library only (never truth).
SELECT p.finding_id, p.order_line_id, CAST(p.invoice_period AS STRING) AS invoice_period, p.gap_code, p.band,
       CAST(p.gap_amt AS DOUBLE) AS gap_amt, CAST(p.recoverable_amt AS DOUBLE) AS recoverable_amt, p.priority_score, p.age_days,
       f.evidence, f.invoice_id,
       CAST(l.billed_amt AS DOUBLE) AS billed, CAST(l.billable_amt AS DOUBLE) AS billable, CAST(l.paid_amt AS DOUBLE) AS paid,
       o.advertiser_name, o.channel, o.bonus_units, p.inferred_match, o.billing_basis, o.end_date AS flight_end, d.booked_daypart,
       c.clause_id, c.section_ref, c.title AS clause_title, c.summary AS clause_summary, c.offers_makegood,
       COALESCE(p.order_line_id, concat('unmatched:', p.finding_id)) AS case_key
FROM ${catalog}.${schema}.gold_findings_priority p
JOIN ${catalog}.${schema}.gold_gap_findings f ON f.finding_id = p.finding_id
LEFT JOIN ${catalog}.${schema}.gold_revenue_ledger l ON l.order_line_id = p.order_line_id AND l.invoice_period = p.invoice_period
LEFT JOIN ${catalog}.${schema}.silver_orders o ON o.order_line_id = p.order_line_id
LEFT JOIN (SELECT order_line_id, max(daypart_booked) AS booked_daypart FROM ${catalog}.${schema}.silver_as_run GROUP BY order_line_id) d
  ON d.order_line_id = p.order_line_id
LEFT JOIN ${catalog}.${schema}.ref_clause_library c ON c.applies_code = p.gap_code;
