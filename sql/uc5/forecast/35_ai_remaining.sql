-- Sales still to come per event and price level from the raw ai_forecast output: sum of the daily forecasts after the cut-off,
-- up to the event date. Negative daily forecasts count as 0. Returns event_id, price_level, rem_p50, rem_p80.
-- Placeholders ${catalog}, ${schema}, ${days_out}.

SELECT r.event_id, r.price_level,
       SUM(GREATEST(r.y_forecast, 0)) AS rem_p50, SUM(GREATEST(r.y_lower, 0)) AS rem_p80
FROM ${catalog}.${schema}.gold_ai_forecast_raw r
JOIN (SELECT DISTINCT event_id, price_level, last_idx FROM ${catalog}.${schema}.gold_sales_daily) d
  ON d.event_id = r.event_id AND d.price_level = r.price_level
WHERE r.days_out = ${days_out} AND r.day_idx > d.last_idx - ${days_out} AND r.day_idx <= d.last_idx
GROUP BY r.event_id, r.price_level
