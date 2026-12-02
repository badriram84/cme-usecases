-- Event totals for scoring the forecast: forecast p50 / p80 per event and days-out point, plus the actual final tickets sold
-- (days_out 0 = sold by the event, carried in forecast_p50). Placeholders ${catalog} and ${schema}.

SELECT event_id, days_out, SUM(forecast_p50) AS forecast_p50, SUM(forecast_p80) AS forecast_p80,
       SUM(sold_to_date) AS sold_to_date, SUM(seats) AS seats
FROM (
  SELECT f.event_id, CAST(f.days_out AS INT) AS days_out, f.forecast_p50, f.forecast_p80, f.sold_to_date, p.seats
  FROM ${catalog}.${schema}.gold_sellthrough_forecast f
  JOIN ${catalog}.${schema}.gold_sales_pace p
    ON p.event_id = f.event_id AND p.section = f.section AND p.price_level = f.price_level AND p.days_out = 0
  UNION ALL
  SELECT event_id, 0 AS days_out, sold_to_date AS forecast_p50, sold_to_date AS forecast_p80, sold_to_date, seats
  FROM ${catalog}.${schema}.gold_sales_pace
  WHERE days_out = 0
) t
GROUP BY event_id, days_out
