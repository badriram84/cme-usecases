-- Gold sales pace: tickets sold by days-before-event, per event x section x price level, at the grid days-out points.
-- Counts only seats that can be sold (status available or sold) that are not accessible or companion seats in the seat map.
-- Placeholders ${catalog}, ${schema} and ${grid} (comma-separated days-out points) are substituted by the job. Re-runnable.

INSERT OVERWRITE ${catalog}.${schema}.gold_sales_pace
WITH seat AS (
  SELECT t.event_id, s.section, t.price_level, t.status, t.face_price, t.sold_at, e.event_date,
         (COALESCE(s.is_accessible, false) OR COALESCE(s.is_companion, false)) AS protected
  FROM ${catalog}.${schema}.silver_ticketer_export t
  JOIN ${catalog}.${schema}.silver_events e ON e.event_id = t.event_id
  JOIN ${catalog}.${schema}.silver_seats s ON s.seat_id = t.seat_id AND s.configuration_id = e.configuration_id
  WHERE t.price_level IS NOT NULL
),
cells AS (
  SELECT event_id, section, price_level,
         SUM(CASE WHEN status IN ('available', 'sold') AND NOT protected THEN 1 ELSE 0 END) AS seats,
         SUM(CASE WHEN status = 'held' AND NOT protected THEN 1 ELSE 0 END) AS held_seats,
         SUM(CASE WHEN status IN ('available', 'sold') AND NOT protected THEN face_price ELSE 0 END) AS face_sum
  FROM seat
  GROUP BY event_id, section, price_level
),
sold AS (
  SELECT event_id, section, price_level, DATEDIFF(event_date, CAST(sold_at AS DATE)) AS d, COUNT(*) AS n
  FROM seat
  WHERE status = 'sold' AND NOT protected
  GROUP BY event_id, section, price_level, DATEDIFF(event_date, CAST(sold_at AS DATE))
),
grid AS (SELECT explode(array(${grid})) AS days_out)
SELECT c.event_id, c.section, CAST(c.price_level AS BIGINT), CAST(g.days_out AS BIGINT), c.seats, c.held_seats,
       COALESCE(SUM(s.n), 0) AS sold_to_date, CAST(c.face_sum AS DECIMAL(18,2)), current_timestamp()
FROM cells c
CROSS JOIN grid g
LEFT JOIN sold s ON s.event_id = c.event_id AND s.section = c.section AND s.price_level = c.price_level AND s.d >= g.days_out
GROUP BY c.event_id, c.section, c.price_level, g.days_out, c.seats, c.held_seats, c.face_sum;
