-- Daily tickets sold per event and price level, zero-filled from the on-sale date to the event date (input of ai_forecast).
-- day_idx 0 = on-sale date. last_idx = days between on-sale and the event. Placeholders ${catalog} and ${schema}. Re-runnable.

INSERT OVERWRITE ${catalog}.${schema}.gold_sales_daily
WITH seat AS (
  SELECT t.event_id, t.price_level, t.status, t.sold_at,
         (COALESCE(s.is_accessible, false) OR COALESCE(s.is_companion, false)) AS protected
  FROM ${catalog}.${schema}.silver_ticketer_export t
  JOIN ${catalog}.${schema}.silver_events e ON e.event_id = t.event_id
  JOIN ${catalog}.${schema}.silver_seats s ON s.seat_id = t.seat_id AND s.configuration_id = e.configuration_id
  WHERE t.price_level IS NOT NULL
),
lv AS (SELECT DISTINCT event_id, price_level FROM seat),
span AS (
  SELECT l.event_id, l.price_level, DATEDIFF(e.event_date, e.on_sale_date) AS last_idx, e.on_sale_date
  FROM lv l JOIN ${catalog}.${schema}.silver_events e ON e.event_id = l.event_id
),
days AS (SELECT event_id, price_level, last_idx, on_sale_date, explode(sequence(0, last_idx)) AS day_idx FROM span),
sold AS (
  SELECT s.event_id, s.price_level, DATEDIFF(CAST(s.sold_at AS DATE), e.on_sale_date) AS day_idx, COUNT(*) AS n
  FROM seat s JOIN ${catalog}.${schema}.silver_events e ON e.event_id = s.event_id
  WHERE s.status = 'sold' AND NOT s.protected
  GROUP BY s.event_id, s.price_level, DATEDIFF(CAST(s.sold_at AS DATE), e.on_sale_date)
)
SELECT d.event_id, CAST(d.price_level AS BIGINT), CAST(d.day_idx AS BIGINT), CAST(COALESCE(s.n, 0) AS BIGINT),
       CAST(d.last_idx AS BIGINT), current_timestamp()
FROM days d LEFT JOIN sold s ON s.event_id = d.event_id AND s.price_level = d.price_level AND s.day_idx = d.day_idx;
