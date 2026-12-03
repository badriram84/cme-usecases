-- 20_ledger: gold_revenue_ledger, one row per order line per invoice month, booked -> served -> verified -> billable -> billed -> paid.
-- Also leaves the temp view l_parts (units and amounts per line-month) for the rule files.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_build job. All money is DECIMAL(18,2).
-- Booked units for a month: spot lines pro-rate by flight days (days in month / flight days); impression lines
-- commit the same units every flight month, so they pro-rate by the share of each month covered by the flight.
-- 3P lines bill on measured impressions, or on measured minus IVT when ${billable_basis_3p} = measured_net_ivt (config/uc1/tolerance_bands.yaml).
-- Contract terms and the day-level definition live in 15_day_terms.sql (mid-month amendments apply from their effective day).
-- Rate maths: net_unit = gross_rate (per 1000 when cpm) x (1 - commission%).

-- First party: placements are summed to line-day first, then to the month.
CREATE OR REPLACE TEMP VIEW l_1p_month AS
SELECT ad_server_line_id, trunc(`date`, 'MM') AS ms, SUM(day_imps) AS served_units, MAX(`date`) AS last_date
FROM (SELECT ad_server_line_id, `date`, SUM(impressions) AS day_imps
      FROM l_d1p GROUP BY ad_server_line_id, `date`)
GROUP BY ad_server_line_id, trunc(`date`, 'MM');

CREATE OR REPLACE TEMP VIEW l_3p_month AS
SELECT ad_server_line_id, trunc(`date`, 'MM') AS ms,
       SUM(measured_impressions) AS measured_units, SUM(COALESCE(ivt_impressions, 0)) AS ivt_units
FROM l_d3p
GROUP BY ad_server_line_id, trunc(`date`, 'MM');

-- Linear: served spots are aired + makegood (preempted spots did not run). Daypart is judged by AIR HOUR: an aired spot is off-daypart
-- when its air hour lies outside the booked daypart's window (l_daypart_window; the label on the spot does not matter), unless a makegood
-- approval covers the daypart the spot aired in, for the approval's own period only (shortfall_period; blank = any month, as for makegoods). A label that differs from the booked daypart while the hour is inside the booked
-- window is only a label mismatch (data-quality note in L06, not a finding).
CREATE OR REPLACE TEMP VIEW l_spot_month AS
SELECT order_line_id, trunc(CAST(air_datetime AS DATE), 'MM') AS ms,
       SUM(CASE WHEN status IN ('aired', 'makegood') THEN 1 ELSE 0 END) AS served_units,
       SUM(CASE WHEN status = 'aired' AND NOT in_window AND NOT EXISTS (
             SELECT 1 FROM ${catalog}.${schema}.silver_makegoods mg WHERE mg.order_line_id = x.order_line_id AND mg.approval_type IS NOT NULL
               AND mg.approved_daypart = x.air_daypart
               AND COALESCE(mg.shortfall_period, trunc(CAST(x.air_datetime AS DATE), 'MM')) = trunc(CAST(x.air_datetime AS DATE), 'MM')) THEN 1 ELSE 0 END) AS off_daypart_spots,
       SUM(CASE WHEN status = 'aired' AND in_window AND daypart_aired <> daypart_booked THEN 1 ELSE 0 END) AS label_mismatch_spots,
       MAX(CAST(air_datetime AS DATE)) AS last_date
FROM (SELECT a.*, hour(a.air_datetime) BETWEEN bw.h_from AND bw.h_to - 1 AS in_window,
             COALESCE(aw.daypart, a.daypart_aired) AS air_daypart
      FROM ${catalog}.${schema}.silver_as_run a
      LEFT JOIN l_daypart_window bw ON bw.daypart = a.daypart_booked
      LEFT JOIN l_daypart_window aw ON hour(a.air_datetime) BETWEEN aw.h_from AND aw.h_to - 1) x
GROUP BY order_line_id, trunc(CAST(air_datetime AS DATE), 'MM');

-- Matched invoice lines per line-month. Usage lines have billed_units; a cancellation fee line has none.
CREATE OR REPLACE TEMP VIEW l_inv_month AS
SELECT matched_order_line_id AS order_line_id, trunc(period_start, 'MM') AS ms,
       SUM(CASE WHEN billed_units IS NOT NULL THEN sgn_units END) AS usage_billed_units,
       SUM(CASE WHEN billed_units IS NOT NULL THEN sgn_amount END) AS usage_billed_amt,
       SUM(CASE WHEN billed_units IS NULL THEN sgn_amount ELSE 0 END) AS fee_billed_amt,
       SUM(sgn_amount) AS billed_total,
       COUNT(CASE WHEN billed_units IS NOT NULL THEN 1 END) AS n_usage_lines,
       MAX(CASE WHEN billed_units IS NOT NULL THEN rate_used END) AS rate_used,
       MAX(CASE WHEN billed_units IS NOT NULL THEN commission_pct_used END) AS comm_used,
       MAX(CASE WHEN billed_units IS NOT NULL THEN billing_basis_used END) AS basis_used,
       MIN(invoice_id) AS invoice_id
FROM m_invoice_lines
WHERE match_status = 'matched'
GROUP BY matched_order_line_id, trunc(period_start, 'MM');

-- Credit memos still standing: not themselves a reversal (re-bill) and not reversed by a later entry.
CREATE OR REPLACE TEMP VIEW l_credit_active AS
SELECT c.credit_memo_id, c.order_line_id, c.invoice_period, c.amount
FROM ${catalog}.${schema}.silver_credit_memo c
WHERE c.reverses_credit_memo_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM ${catalog}.${schema}.silver_credit_memo r WHERE r.reverses_credit_memo_id = c.credit_memo_id);

-- Makegood cover per line-month: makegoods for that delivery month (shortfall_period; blank = any month) scheduled from the month start up to the makegood's window end (no window = open),
-- and the standing credit memo amount linked to a makegood for that month.
CREATE OR REPLACE TEMP VIEW l_mg_month AS
SELECT f.order_line_id, f.ms,
       COUNT(CASE WHEN COALESCE(m.shortfall_period, f.ms) = f.ms AND m.scheduled_date >= f.ms AND m.scheduled_date <= COALESCE(m.window_end_date, DATE'9999-12-31') THEN 1 END) AS n_in_window,
       SUM(CASE WHEN ca.credit_memo_id IS NOT NULL AND ca.invoice_period = f.ms THEN ca.amount ELSE 0 END) AS credited_amt
FROM l_flight_months f
JOIN ${catalog}.${schema}.silver_makegoods m ON m.order_line_id = f.order_line_id
LEFT JOIN l_credit_active ca ON ca.credit_memo_id = m.credit_memo_id
GROUP BY f.order_line_id, f.ms;

-- Days a verification vendor was down (matched on vendor), and 1P / 3P units per line-month on the days outside any outage.
CREATE OR REPLACE TEMP VIEW l_outage_days AS
SELECT DISTINCT vendor, d FROM ${catalog}.${schema}.silver_vendor_outage LATERAL VIEW explode(sequence(start_date, end_date)) t AS d;

CREATE OR REPLACE TEMP VIEW l_outage_month AS
SELECT a.ad_server_line_id, trunc(a.`date`, 'MM') AS ms,
       SUM(CASE WHEN o.d IS NULL THEN a.p1 END) AS served_ex_outage,
       SUM(CASE WHEN o.d IS NULL THEN a.p3 END) AS measured_ex_outage,
       SUM(CASE WHEN o.d IS NOT NULL THEN 1 ELSE 0 END) AS outage_days
FROM (SELECT d1.ad_server_line_id, d1.`date`, d1.p1, v.measured_impressions AS p3, v.vendor
      FROM (SELECT ad_server_line_id, `date`, SUM(impressions) AS p1 FROM l_d1p GROUP BY ad_server_line_id, `date`) d1
      JOIN l_d3p v ON v.ad_server_line_id = d1.ad_server_line_id AND v.`date` = d1.`date`) a
LEFT JOIN l_outage_days o ON a.`date` = o.d AND a.vendor = o.vendor   -- an outage clears only rows of its own vendor
GROUP BY a.ad_server_line_id, trunc(a.`date`, 'MM');

-- Payments are applied to an invoice, so cash is spread over its lines pro rata to the billed amount.
CREATE OR REPLACE TEMP VIEW l_paid_month AS
SELECT l.matched_order_line_id AS order_line_id, trunc(l.period_start, 'MM') AS ms,
       SUM(COALESCE(p.paid, 0) * l.sgn_amount / NULLIF(t.inv_total, 0)) AS paid_alloc
FROM m_invoice_lines l
JOIN (SELECT invoice_id, SUM(sgn_amount) AS inv_total FROM m_invoice_lines GROUP BY invoice_id) t
  ON l.invoice_id = t.invoice_id
LEFT JOIN (SELECT invoice_id AS remittance_invoice_id, SUM(paid_cash) AS paid
           FROM m_pay_inv GROUP BY invoice_id) p
  ON l.invoice_id = p.remittance_invoice_id
WHERE l.match_status = 'matched'
GROUP BY l.matched_order_line_id, trunc(l.period_start, 'MM');

-- Cancelled lines: the last service day comes from delivery, the notice given is last service day minus cancel date.
CREATE OR REPLACE TEMP VIEW l_cancel AS
SELECT o.order_line_id, o.cancellation_notice_days AS notice_days, ls.last_service_date,
       trunc(ls.last_service_date, 'MM') AS stop_ms,
       datediff(ls.last_service_date, o.cancelled_date) AS given_days
FROM ${catalog}.${schema}.silver_orders o
JOIN (SELECT order_line_id, MAX(last_date) AS last_service_date FROM (
        SELECT o2.order_line_id, d.last_date FROM l_1p_month d
          JOIN ${catalog}.${schema}.silver_orders o2 ON d.ad_server_line_id = o2.ad_server_line_id
        UNION ALL
        SELECT order_line_id, last_date FROM l_spot_month)
      GROUP BY order_line_id) ls ON o.order_line_id = ls.order_line_id
WHERE o.cancelled_date IS NOT NULL;

CREATE OR REPLACE TEMP VIEW l_parts AS
WITH w AS (
  SELECT f.*, SUM(f.overlap_days / f.dim) OVER (PARTITION BY f.order_line_id) AS frac_total
  FROM l_flight_months f
),
b AS (
  -- Terms and units come from the day-level view (15_day_terms.sql). Where no term moves inside the month the month formulas below equal the
  -- day sums and are kept; where one does (mid-month amendment) the day sums are used and the unit rate is the units-weighted one.
  SELECT o.order_id, o.order_line_id, o.ad_server_line_id, w.ms, o.channel, dm.basis_eom AS billing_basis, o.guarantee_type,
         o.unit_type, o.rate_type, dm.rate_eom AS gross_rate, dm.comm_eom AS comm,
         dm.booked_total_eom AS booked_total, o.cancelled_date, o.billing_cap_pct, dm.bonus_avg AS bonus_units, o.cancelled_by, o.cancellation_notice_days AS notice_days, w.flight_days,
         dm.terms_changed, dm.basis_units_sum, dm.booked_amt_raw, dm.served_amt_raw, dm.verified_amt_raw, dm.basis_amt_raw,
         CAST(CASE WHEN dm.terms_changed THEN dm.booked_units_sum
                   ELSE dm.booked_total_eom * CASE WHEN o.unit_type = 'spots' THEN w.overlap_days / w.flight_days
                                                   ELSE (w.overlap_days / w.dim) / w.frac_total END END AS DECIMAL(18,4)) AS booked_units,
         CASE WHEN dm.terms_changed THEN COALESCE(dm.basis_amt_raw / NULLIF(dm.basis_units_sum, 0), dm.net_unit_eom) ELSE dm.net_unit_eom END AS net_unit
  FROM w JOIN ${catalog}.${schema}.silver_orders o ON w.order_line_id = o.order_line_id
  JOIN l_day_month dm ON w.order_line_id = dm.order_line_id AND w.ms = dm.ms
),
u AS (
  SELECT b.*,
         CAST(COALESCE(p1.served_units, sp.served_units) AS DECIMAL(18,4)) AS served_units,
         CAST(d3.measured_units AS DECIMAL(18,4)) AS measured_units,
         CAST(d3.ivt_units AS DECIMAL(18,4)) AS ivt_units,
         CAST(COALESCE(sp.off_daypart_spots, 0) AS DECIMAL(18,4)) AS off_daypart_spots,
         CAST(COALESCE(sp.label_mismatch_spots, 0) AS DECIMAL(18,4)) AS label_mismatch_spots,
         CAST(i.usage_billed_units AS DECIMAL(18,4)) AS usage_billed_units,
         i.usage_billed_amt, COALESCE(i.fee_billed_amt, 0) AS fee_billed_amt, COALESCE(i.billed_total, 0) AS billed_total,
         COALESCE(i.n_usage_lines, 0) > 0 AS has_usage_invoice,
         i.rate_used, i.comm_used, i.basis_used, i.invoice_id,
         COALESCE(pm.paid_alloc, 0) AS paid_alloc,
         COALESCE(mg.n_in_window, 0) > 0 AS has_makegood,
         CAST(COALESCE(mg.credited_amt, 0) AS DECIMAL(18,2)) AS credited_amt,
         COALESCE(fw.n, 0) > 0 AS has_fee_waiver,
         ox.served_ex_outage, ox.measured_ex_outage, COALESCE(ox.outage_days, 0) AS outage_days,
         c.given_days, c.last_service_date,
         CASE WHEN c.notice_days IS NOT NULL AND c.given_days < c.notice_days AND COALESCE(b.cancelled_by, '') <> 'seller'
              THEN CAST(ROUND(b.booked_total * b.net_unit / b.flight_days * (c.notice_days - c.given_days), 2) AS DECIMAL(18,2))
              ELSE CAST(0 AS DECIMAL(18,2)) END AS fee_owed
  FROM b
  LEFT JOIN l_1p_month p1 ON b.ad_server_line_id = p1.ad_server_line_id AND b.ms = p1.ms
  LEFT JOIN l_3p_month d3 ON b.ad_server_line_id = d3.ad_server_line_id AND b.ms = d3.ms
  LEFT JOIN l_spot_month sp ON b.order_line_id = sp.order_line_id AND b.ms = sp.ms
  LEFT JOIN l_inv_month i ON b.order_line_id = i.order_line_id AND b.ms = i.ms
  LEFT JOIN l_paid_month pm ON b.order_line_id = pm.order_line_id AND b.ms = pm.ms
  LEFT JOIN l_mg_month mg ON b.order_line_id = mg.order_line_id AND b.ms = mg.ms
  LEFT JOIN (SELECT order_line_id, COUNT(*) AS n FROM ${catalog}.${schema}.silver_fee_waiver WHERE waiver_type = 'cancellation' GROUP BY order_line_id) fw
    ON b.order_line_id = fw.order_line_id
  LEFT JOIN l_outage_month ox ON b.ad_server_line_id = ox.ad_server_line_id AND b.ms = ox.ms
  LEFT JOIN l_cancel c ON b.order_line_id = c.order_line_id AND b.ms = c.stop_ms
  WHERE COALESCE(p1.served_units, d3.measured_units, sp.served_units) IS NOT NULL OR i.order_line_id IS NOT NULL
)
SELECT u.*,
       CASE WHEN u.terms_changed THEN u.basis_units_sum
            ELSE CASE u.billing_basis WHEN '1p' THEN u.served_units
                            WHEN '3p' THEN u.measured_units - CASE WHEN '${billable_basis_3p}' = 'measured_net_ivt' THEN COALESCE(u.ivt_units, 0) ELSE 0 END
                            ELSE u.booked_units END END AS basis_units,
       CAST(ROUND(CASE WHEN u.terms_changed THEN u.booked_amt_raw ELSE u.booked_units * u.net_unit END, 2) AS DECIMAL(18,2)) AS booked_amt,
       CAST(ROUND(CASE WHEN u.terms_changed THEN u.served_amt_raw ELSE u.served_units * u.net_unit END, 2) AS DECIMAL(18,2)) AS served_amt,
       CAST(ROUND(CASE WHEN u.terms_changed THEN u.verified_amt_raw ELSE (u.measured_units - u.ivt_units) * u.net_unit END, 2) AS DECIMAL(18,2)) AS verified_amt,
       CAST(ROUND(CASE WHEN u.terms_changed THEN u.basis_amt_raw
                       ELSE (CASE u.billing_basis WHEN '1p' THEN u.served_units
                            WHEN '3p' THEN u.measured_units - CASE WHEN '${billable_basis_3p}' = 'measured_net_ivt' THEN COALESCE(u.ivt_units, 0) ELSE 0 END
                            ELSE u.booked_units END) * u.net_unit END, 2) AS DECIMAL(18,2)) AS basis_amt
FROM u;

INSERT OVERWRITE ${catalog}.${schema}.gold_revenue_ledger
SELECT
  order_line_id,
  ms AS invoice_period,
  booked_amt,
  served_amt,
  verified_amt,
  CAST(COALESCE(basis_amt, 0) + fee_owed AS DECIMAL(18,2)) AS billable_amt,
  CAST(billed_total AS DECIMAL(18,2)) AS billed_amt,
  CAST(ROUND(paid_alloc, 2) AS DECIMAL(18,2)) AS paid_amt,
  CAST(NULL AS DECIMAL(18,2)) AS gap_amt,
  CAST(NULL AS STRING) AS gap_code,
  CAST(NULL AS STRING) AS gap_reason,
  CAST(NULL AS DOUBLE) AS confidence,
  CAST(NULL AS STRING) AS status,
  CAST(NULL AS DOUBLE) AS priority_score,
  current_timestamp() AS updated_at
FROM l_parts;
