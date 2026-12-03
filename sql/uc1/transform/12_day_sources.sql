-- 12_day_sources: flight months and de-duplicated daily delivery, shared by 15_day_terms.sql and 20_ledger.sql.
-- Placeholders ${catalog} and ${schema} are substituted by the uc1_build job.

-- The booked flight: start to end_orig. end_orig is the order end date, or the end of its month when the flight starts on the 1st and
-- ${flight_whole_months} is true (booked in whole months; an end date inside the last month is then a trim, see 15_day_terms.sql).
CREATE OR REPLACE TEMP VIEW l_orders_flight AS
SELECT order_line_id, start_date, end_date AS end_cur,
       CASE WHEN ${flight_whole_months} AND day(start_date) = 1 THEN last_day(end_date) ELSE end_date END AS end_orig
FROM ${catalog}.${schema}.silver_orders;

CREATE OR REPLACE TEMP VIEW l_flight_months AS
SELECT o.order_line_id, m.ms,
       datediff(least(o.end_orig, last_day(m.ms)), greatest(o.start_date, m.ms)) + 1 AS overlap_days,
       day(last_day(m.ms)) AS dim,
       datediff(o.end_orig, o.start_date) + 1 AS flight_days
FROM l_orders_flight o
LATERAL VIEW explode(sequence(trunc(o.start_date, 'MM'), trunc(o.end_orig, 'MM'), INTERVAL 1 MONTH)) m AS ms;

-- Booked daypart windows by air hour (config/uc1/tolerance_bands.yaml daypart_windows).
CREATE OR REPLACE TEMP VIEW l_daypart_window AS
SELECT * FROM VALUES ${daypart_windows_values} AS t(daypart, h_from, h_to);

-- Source hygiene. A 1P file sent twice carries identical rows: each placement-day counts once. A re-sent 3P file carries a higher
-- file_version: only the latest version of a vendor day counts.
CREATE OR REPLACE TEMP VIEW l_d1p AS
SELECT DISTINCT ad_server_line_id, `date`, placement_id, impressions, clicks FROM ${catalog}.${schema}.silver_delivery_1p;

CREATE OR REPLACE TEMP VIEW l_d3p AS
SELECT * EXCEPT (mv) FROM (
  SELECT *, MAX(COALESCE(file_version, 1)) OVER (PARTITION BY ad_server_line_id, `date`, vendor) AS mv
  FROM ${catalog}.${schema}.silver_verification_3p)
WHERE COALESCE(file_version, 1) = mv;
