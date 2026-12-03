-- 15_day_terms: contract terms and delivery per order line per DAY, summed to the line-month for 20_ledger.sql.
-- Day-level definition: an amendment (billing basis, rate, commission, booked units, bonus units) applies only to days on or after its
-- effective date; earlier days keep the old terms. Billable per day = units_day x rate_day x (1 - commission_day), with units_day on
-- the billing basis in force that day (1p served, 3p measured, currency booked). The month is the SUM of its days: rates are never averaged.
-- The order end date is a term too: an end_date amendment (or an order end date inside the last booked month, see l_orders_flight) drops the
-- booked units of the days after it, by days; the per-day booking stays that of the booked flight.
-- Placeholders ${catalog}, ${schema}, ${billable_basis_3p}, ${flight_whole_months} are substituted by the uc1_build job.

-- Linear spots per air day (aired + makegood count as served).
CREATE OR REPLACE TEMP VIEW l_spot_day AS
SELECT order_line_id, CAST(air_datetime AS DATE) AS d, SUM(CASE WHEN status IN ('aired', 'makegood') THEN 1 ELSE 0 END) AS spots
FROM ${catalog}.${schema}.silver_as_run GROUP BY order_line_id, CAST(air_datetime AS DATE);

-- Delivery per ad server line-day, mapped to the order line (1P placements summed to the day first).
CREATE OR REPLACE TEMP VIEW l_dev_day AS
SELECT order_line_id, d, SUM(served) AS served, SUM(measured) AS measured, SUM(ivt) AS ivt FROM (
  SELECT o.order_line_id, p.`date` AS d, p.imps AS served, CAST(NULL AS BIGINT) AS measured, CAST(NULL AS BIGINT) AS ivt
  FROM (SELECT ad_server_line_id, `date`, SUM(impressions) AS imps FROM l_d1p GROUP BY ad_server_line_id, `date`) p
  JOIN ${catalog}.${schema}.silver_orders o ON o.ad_server_line_id = p.ad_server_line_id
  UNION ALL
  SELECT o.order_line_id, v.`date`, CAST(NULL AS BIGINT), SUM(v.measured_impressions), SUM(COALESCE(v.ivt_impressions, 0))
  FROM l_d3p v JOIN ${catalog}.${schema}.silver_orders o ON o.ad_server_line_id = v.ad_server_line_id
  GROUP BY o.order_line_id, v.`date`
  UNION ALL
  SELECT order_line_id, d, spots, CAST(NULL AS BIGINT), CAST(NULL AS BIGINT) FROM l_spot_day)
GROUP BY order_line_id, d;

-- Grid: every flight day plus every delivery day (delivery recorded outside the flight still belongs to its month).
CREATE OR REPLACE TEMP VIEW l_days AS
SELECT order_line_id, d FROM (
  SELECT order_line_id, explode(sequence(start_date, end_orig)) AS d FROM l_orders_flight
  UNION SELECT order_line_id, d FROM l_dev_day);

-- Latest amendment per field effective on or before each day.
CREATE OR REPLACE TEMP VIEW l_day_amend AS
SELECT g.order_line_id, g.d, a.field, max_by(a.new_value, a.effective_date) AS new_value
FROM l_days g JOIN ${catalog}.${schema}.silver_io_amendment a ON a.order_line_id = g.order_line_id AND a.effective_date <= g.d
GROUP BY g.order_line_id, g.d, a.field;

CREATE OR REPLACE TEMP VIEW l_day_terms AS
WITH t AS (
  SELECT order_line_id, d,
         max(CASE WHEN field = 'billing_basis' THEN new_value END) AS basis,
         CAST(max(CASE WHEN field = 'rate' THEN new_value END) AS DECIMAL(18,6)) AS gross_rate,
         CAST(max(CASE WHEN field = 'commission' THEN new_value END) AS DECIMAL(9,6)) AS comm,
         CAST(max(CASE WHEN field = 'booked_units' THEN new_value END) AS DECIMAL(18,4)) AS booked_total,
         CAST(max(CASE WHEN field = 'bonus_units' THEN new_value END) AS DECIMAL(18,4)) AS bonus_total,
         CAST(max(CASE WHEN field = 'end_date' THEN new_value END) AS DATE) AS end_eff
  FROM l_day_amend GROUP BY order_line_id, d),
fr AS (SELECT order_line_id, SUM(overlap_days / dim) AS frac_total FROM l_flight_months GROUP BY order_line_id)
SELECT g.order_line_id, g.d, trunc(g.d, 'MM') AS ms,
       COALESCE(t.basis, o.billing_basis) AS billing_basis,
       COALESCE(t.gross_rate, o.gross_rate) AS gross_rate,
       COALESCE(t.comm, o.agency_commission_pct, 0) AS comm,
       COALESCE(t.booked_total, o.booked_units) AS booked_total,
       COALESCE(t.bonus_total, o.bonus_units) AS bonus_total,
       CAST(COALESCE(t.gross_rate, o.gross_rate) AS DOUBLE) / CASE WHEN o.rate_type = 'cpm' THEN 1000 ELSE 1 END
         * (1 - COALESCE(t.comm, o.agency_commission_pct, 0) / 100) AS net_unit,
       CASE WHEN g.d BETWEEN o.start_date AND least(o.end_date, COALESCE(t.end_eff, o.end_date))
            THEN CAST(COALESCE(t.booked_total, o.booked_units) AS DOUBLE)
                 * CASE WHEN o.unit_type = 'spots' THEN 1.0 / (datediff(f.end_orig, o.start_date) + 1)
                        ELSE 1.0 / day(last_day(g.d)) / fr.frac_total END
            ELSE 0.0 END AS booked_day,
       CASE WHEN g.d BETWEEN o.start_date AND f.end_orig AND g.d > least(o.end_date, COALESCE(t.end_eff, o.end_date)) THEN 1 ELSE 0 END AS trimmed_day,
       dv.served, dv.measured, dv.ivt
FROM l_days g
JOIN ${catalog}.${schema}.silver_orders o ON o.order_line_id = g.order_line_id
JOIN fr ON fr.order_line_id = g.order_line_id
JOIN l_orders_flight f ON f.order_line_id = g.order_line_id
LEFT JOIN t ON t.order_line_id = g.order_line_id AND t.d = g.d
LEFT JOIN l_dev_day dv ON dv.order_line_id = g.order_line_id AND dv.d = g.d;

-- Per line-month: sums of the day-level units and amounts, the terms in force on the month's last day, and whether any term moved inside the month.
CREATE OR REPLACE TEMP VIEW l_day_month AS
WITH x AS (
  SELECT *, CASE billing_basis WHEN '1p' THEN served
                               WHEN '3p' THEN measured - CASE WHEN '${billable_basis_3p}' = 'measured_net_ivt' THEN COALESCE(ivt, 0) ELSE 0 END
                               ELSE booked_day END AS basis_day
  FROM l_day_terms)
SELECT order_line_id, ms,
       SUM(booked_day) AS booked_units_sum, SUM(basis_day) AS basis_units_sum,
       SUM(booked_day * net_unit) AS booked_amt_raw, SUM(served * net_unit) AS served_amt_raw,
       SUM((measured - COALESCE(ivt, 0)) * net_unit) AS verified_amt_raw, SUM(basis_day * net_unit) AS basis_amt_raw,
       max_by(billing_basis, d) AS basis_eom, max_by(gross_rate, d) AS rate_eom, max_by(comm, d) AS comm_eom,
       max_by(booked_total, d) AS booked_total_eom, AVG(bonus_total) AS bonus_avg, max_by(net_unit, d) AS net_unit_eom,
       (COUNT(DISTINCT concat_ws('|', billing_basis, CAST(gross_rate AS STRING), CAST(comm AS STRING), CAST(booked_total AS STRING))) > 1
        OR SUM(trimmed_day) > 0) AS terms_changed          -- a trimmed flight also takes the day sums
FROM x GROUP BY order_line_id, ms;
