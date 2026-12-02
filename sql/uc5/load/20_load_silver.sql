-- Load the validated standard-set frames (temp views stg_<table>, made by the uc5_generate job) into the silver tables.
-- Money is cast to DECIMAL(18,2) and scores/coordinates to DECIMAL(9,4)/DECIMAL(18,4) here, in SQL.
-- Columns added later by ALTER (sql/uc5/ddl/40_silver_flags.sql) sit after _ingested_at, so they come last in the SELECT.
-- Placeholders ${catalog}, ${schema} and ${source_dir} are substituted by the job. Re-runnable (INSERT OVERWRITE).

INSERT OVERWRITE ${catalog}.${schema}.silver_events
SELECT event_id, venue_id, configuration_id, category, event_date, on_sale_date, state,
       '${source_dir}/events.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_events;

INSERT OVERWRITE ${catalog}.${schema}.silver_seats
SELECT venue_id, configuration_id, section, `row`, seat_number, seat_id,
       CAST(x AS DECIMAL(18,4)), CAST(y AS DECIMAL(18,4)), is_accessible, is_companion,
       CAST(view_score AS DECIMAL(9,4)), CAST(distance_score AS DECIMAL(9,4)),
       '${source_dir}/seats.csv' AS _source_file, current_timestamp() AS _ingested_at,
       aisle_pair_seat_id
FROM stg_seats;

INSERT OVERWRITE ${catalog}.${schema}.silver_deal_sheet
SELECT event_id, deal_capacity, scale_levels, CAST(min_price AS DECIMAL(18,2)), CAST(max_price AS DECIMAL(18,2)),
       '${source_dir}/deal_sheet.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_deal_sheet;

INSERT OVERWRITE ${catalog}.${schema}.silver_kill_sheet
SELECT event_id, section, `row`, seat_from, seat_to, reason, status,
       '${source_dir}/kill_sheet.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_kill_sheet;

INSERT OVERWRITE ${catalog}.${schema}.silver_holds
SELECT event_id, party, section, `row`, seat_from, seat_to, release_date,
       '${source_dir}/holds.csv' AS _source_file, current_timestamp() AS _ingested_at,
       accessible_flag
FROM stg_holds;

INSERT OVERWRITE ${catalog}.${schema}.truth_manifest_errors
SELECT event_id, check_code, COALESCE(section, '') AS section, COALESCE(`row`, '') AS `row`,
       COALESCE(seat, '') AS seat, description
FROM stg_truth_manifest_errors;

INSERT OVERWRITE ${catalog}.${schema}.truth_pricing_planted
SELECT event_id, section, planted, CAST(magnitude_pct AS DECIMAL(9,6))
FROM stg_truth_pricing;

INSERT OVERWRITE ${catalog}.${schema}.truth_pricing_oracle
SELECT event_id, section_id, CAST(face_price AS DECIMAL(18,2)), CAST(true_value_price AS DECIMAL(18,2)),
       CAST(gap_pct AS DECIMAL(9,6)), gap_source
FROM stg_truth_oracle;

INSERT OVERWRITE ${catalog}.${schema}.truth_decoys
SELECT event_id, decoy_type, check_code, COALESCE(section, '') AS section, COALESCE(`row`, '') AS `row`,
       COALESCE(seat, '') AS seat, description
FROM stg_truth_decoys;

INSERT OVERWRITE ${catalog}.${schema}.truth_guardrail_planted
SELECT event_id, guardrail, COALESCE(section, '') AS section, CAST(price_level AS BIGINT), description
FROM stg_truth_guardrail;

INSERT OVERWRITE ${catalog}.${schema}.silver_event_context
SELECT event_id, dow, month, CAST(team_form AS DECIMAL(9,6)), competing, weather, NULLIF(artist_tier, ''),
       '${source_dir}/event_context.csv' AS _source_file, current_timestamp() AS _ingested_at
FROM stg_event_context;
