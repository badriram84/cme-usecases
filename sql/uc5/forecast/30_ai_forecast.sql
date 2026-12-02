-- ai_forecast on the SQL warehouse: remaining daily sales per event and price level from the day each forecast is made.
-- Series: daily tickets sold from the on-sale date to the cut-off (event date - days_out); forecast to the event date.
-- The interval bounds are the 20th / 80th percentile (interval width 0.6); the lower bound is the cautious case.
-- Placeholders ${catalog}, ${schema}, ${days_out}, ${interval_width}, ${horizon_date} (the latest event date on the series axis). Run by uc5_forecast through the warehouse.

INSERT OVERWRITE ${catalog}.${schema}.gold_ai_forecast_raw PARTITION (days_out = ${days_out})
SELECT split(grp, '[|]')[0] AS event_id, CAST(split(grp, '[|]')[1] AS BIGINT) AS price_level,
       CAST(DATEDIFF(ds, DATE'2000-01-01') AS BIGINT) AS day_idx, y_forecast, y_lower, y_upper
FROM ai_forecast(
  TABLE(SELECT concat(event_id, '|', price_level) AS grp, DATE_ADD(DATE'2000-01-01', CAST(day_idx AS INT)) AS ds,
               CAST(sold AS DOUBLE) AS y
        FROM ${catalog}.${schema}.gold_sales_daily
        WHERE day_idx <= last_idx - ${days_out}),
  horizon => '${horizon_date}',
  group_col => 'grp', time_col => 'ds', value_col => 'y', prediction_interval_width => ${interval_width});
