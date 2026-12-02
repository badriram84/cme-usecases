-- Inputs for price bands and the allotment board: one row per event x section as of `days_out` days before the event.
-- Seat value from view and distance scores, tickets sold so far, average face price, resale-to-face ratio over the 7 days
-- up to the cut-off, deal sheet limits, jurisdiction caps, holds, and the forecast (when gold_sellthrough_forecast has it).
-- Nothing dated after the decision day (event date - days_out) goes in: sales are counted from gold_sales_pace at days_out, resale from the
-- 7 days up to the cut-off, the forecast at days_out. last_resale_date lets the job prove it (engine.lookahead_violations).
-- Placeholders ${catalog}, ${schema}, ${days_out}, ${w_view}, ${w_dist}. Read by uc5_price and uc5_allot.

WITH sec AS (
  SELECT event_id, section, SUM(seats) AS seats, SUM(held_seats) AS held_seats, SUM(sold_to_date) AS sold,
         SUM(face_sum) AS face_sum
  FROM ${catalog}.${schema}.gold_sales_pace
  WHERE days_out = ${days_out}
  GROUP BY event_id, section
),
val AS (
  SELECT e.event_id, s.section,
         AVG(${w_view} * s.view_score + ${w_dist} * s.distance_score) AS seat_value,
         SUM(CASE WHEN s.is_accessible OR s.is_companion THEN 1 ELSE 0 END) AS ada_seats
  FROM ${catalog}.${schema}.silver_events e
  JOIN ${catalog}.${schema}.silver_seats s ON s.configuration_id = e.configuration_id
  GROUP BY e.event_id, s.section
),
resale AS (
  SELECT r.event_id, r.section, AVG(r.price) AS avg_resale, MAX(CAST(r.snapshot_at AS DATE)) AS last_resale_date
  FROM ${catalog}.${schema}.silver_resale_snapshots r
  JOIN ${catalog}.${schema}.silver_events e ON e.event_id = r.event_id
  WHERE CAST(r.snapshot_at AS DATE) BETWEEN DATE_SUB(e.event_date, ${days_out} + 6) AND DATE_SUB(e.event_date, ${days_out})
  GROUP BY r.event_id, r.section
),
fc AS (
  SELECT event_id, section, SUM(forecast_p50) AS forecast_p50, SUM(forecast_p80) AS forecast_p80, MAX(method) AS method
  FROM ${catalog}.${schema}.gold_sellthrough_forecast
  WHERE days_out = ${days_out}
  GROUP BY event_id, section
),
hold AS (
  SELECT event_id, section, MIN(release_date) AS first_release
  FROM ${catalog}.${schema}.silver_holds
  GROUP BY event_id, section
)
SELECT sec.event_id, sec.section, e.category, e.event_date, e.state, CAST(sec.seats AS INT) AS seats,
       CAST(sec.held_seats AS INT) AS held_seats, CAST(sec.sold AS INT) AS sold,
       CAST(sec.face_sum / NULLIF(sec.seats, 0) AS DOUBLE) AS avg_face, CAST(val.seat_value AS DOUBLE) AS seat_value,
       CAST(val.ada_seats AS INT) AS ada_seats,
       CAST(resale.avg_resale / NULLIF(sec.face_sum / NULLIF(sec.seats, 0), 0) AS DOUBLE) AS resale_ratio, resale.last_resale_date,
       CAST(d.min_price AS DOUBLE) AS deal_min_price, CAST(d.max_price AS DOUBLE) AS deal_max_price,
       CAST(j.resale_markup_cap_pct AS DOUBLE) AS markup_cap_pct, CAST(j.fee_cap_pct AS DOUBLE) AS fee_cap_pct,
       fc.forecast_p50, fc.forecast_p80, fc.method, hold.first_release
FROM sec
JOIN ${catalog}.${schema}.silver_events e ON e.event_id = sec.event_id
JOIN val ON val.event_id = sec.event_id AND val.section = sec.section
LEFT JOIN resale ON resale.event_id = sec.event_id AND resale.section = sec.section
LEFT JOIN ${catalog}.${schema}.silver_deal_sheet d ON d.event_id = sec.event_id
LEFT JOIN ${catalog}.${schema}.gold_jurisdiction_rule j ON j.state = e.state
LEFT JOIN fc ON fc.event_id = sec.event_id AND fc.section = sec.section
LEFT JOIN hold ON hold.event_id = sec.event_id AND hold.section = sec.section
