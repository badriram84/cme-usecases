-- Write price bands from the staged frames stg_price_levels and stg_price_signals (made by uc5_price).
-- Money to DECIMAL(18,2), percents and ratios to DECIMAL(9,6), here in SQL. Re-runnable (INSERT OVERWRITE).
-- Placeholders ${catalog} and ${schema} are substituted by the job.

INSERT OVERWRITE ${catalog}.${schema}.gold_price_recommendation
SELECT event_id, price_level, CAST(recommended_face AS DECIMAL(18,2)), CAST(all_in_price AS DECIMAL(18,2)),
       CAST(max_price AS DECIMAL(18,2)), seats_at_price, CAST(`floor` AS DECIMAL(18,2)), CAST(`ceiling` AS DECIMAL(18,2)),
       reason_codes, current_timestamp(), CAST(current_face AS DECIMAL(18,2)), CAST(change_pct AS DECIMAL(9,6)), days_out
FROM stg_price_levels;

INSERT OVERWRITE ${catalog}.${schema}.gold_price_section_signal
SELECT event_id, section, CAST(seat_value AS DECIMAL(9,6)), CAST(pace_ratio AS DECIMAL(9,6)),
       CAST(resale_ratio AS DECIMAL(9,6)), CAST(score AS DECIMAL(9,6)), direction, CAST(change_pct AS DECIMAL(9,6)),
       reason_codes, current_timestamp()
FROM stg_price_signals;
