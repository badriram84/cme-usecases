-- Ledger summary for the app: booked -> served -> verified -> billable -> billed -> paid (DECIMAL(18,2) sums read as DOUBLE). Placeholders ${catalog}, ${schema}.
SELECT CAST(SUM(booked_amt) AS DOUBLE) AS booked, CAST(SUM(served_amt) AS DOUBLE) AS served, CAST(SUM(verified_amt) AS DOUBLE) AS verified,
       CAST(SUM(billable_amt) AS DOUBLE) AS billable, CAST(SUM(billed_amt) AS DOUBLE) AS billed, CAST(SUM(paid_amt) AS DOUBLE) AS paid
FROM ${catalog}.${schema}.gold_revenue_ledger;
