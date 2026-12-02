-- Write the allotment board from the staged frame stg_allotment (made by uc5_allot). One decision day at a time (rows of other days_out values are kept); re-runnable.
-- Placeholders ${catalog}, ${schema} and ${days_out} are substituted by the job.

DELETE FROM ${catalog}.${schema}.gold_allotment_recommendation WHERE days_out = ${days_out} OR days_out IS NULL;

INSERT INTO ${catalog}.${schema}.gold_allotment_recommendation
SELECT event_id, section, action, qty, CAST(floor_price AS DECIMAL(18,2)), CAST(by_date AS DATE),
       expected_unsold_p50, expected_unsold_p80, rationale, current_timestamp(),
       CAST(max_price AS DECIMAL(18,2)), reason_codes, seats_left, days_out
FROM stg_allotment;
