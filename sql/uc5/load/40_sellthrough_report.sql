-- Sell-through of sellable seats (not killed, held, operational, accessible or companion) over the whole season, by event type
-- and by bowl (lower 1xx, upper 2xx, floor F*). Printed by uc5_generate after the load. Placeholders ${catalog}, ${schema}.

WITH seat AS (
  SELECT e.category,
         CASE WHEN s.section LIKE '2%' THEN 'upper' WHEN s.section LIKE 'F%' THEN 'floor' ELSE 'lower' END AS bowl,
         t.status
  FROM ${catalog}.${schema}.silver_ticketer_export t
  JOIN ${catalog}.${schema}.silver_events e ON e.event_id = t.event_id
  JOIN ${catalog}.${schema}.silver_seats s ON s.seat_id = t.seat_id AND s.configuration_id = e.configuration_id
  WHERE t.status IN ('available', 'sold') AND NOT (COALESCE(s.is_accessible, false) OR COALESCE(s.is_companion, false))
),
by_type AS (
  SELECT 'event type' AS cut, category AS grp, COUNT(*) AS seats, SUM(CASE WHEN status = 'sold' THEN 1 ELSE 0 END) AS sold
  FROM seat GROUP BY category
),
by_bowl AS (
  SELECT 'bowl' AS cut, bowl AS grp, COUNT(*) AS seats, SUM(CASE WHEN status = 'sold' THEN 1 ELSE 0 END) AS sold
  FROM seat GROUP BY bowl
),
total AS (
  SELECT 'all' AS cut, 'all events' AS grp, COUNT(*) AS seats, SUM(CASE WHEN status = 'sold' THEN 1 ELSE 0 END) AS sold FROM seat
)
SELECT cut, grp, seats, sold, ROUND(sold / seats, 3) AS sell_through
FROM (SELECT * FROM by_type UNION ALL SELECT * FROM by_bowl UNION ALL SELECT * FROM total)
ORDER BY CASE cut WHEN 'all' THEN 0 WHEN 'event type' THEN 1 ELSE 2 END, grp
