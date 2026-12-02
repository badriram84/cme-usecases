-- Write the forecast from the staged frame stg_forecast (made by uc5_forecast). Re-runnable (INSERT OVERWRITE).
-- Placeholders ${catalog} and ${schema} are substituted by the job.

INSERT OVERWRITE ${catalog}.${schema}.gold_sellthrough_forecast
SELECT event_id, section, price_level, days_out, sold_to_date, forecast_p50, forecast_p80, method, current_timestamp()
FROM stg_forecast;
