-- Write the manifest engine output from the staged frames stg_waterfall and stg_issues (made by uc5_build_manifest).
-- Counts stay BIGINT; the variance percent is cast to DECIMAL(9,6) here. Re-runnable (INSERT OVERWRITE).
-- Placeholders ${catalog} and ${schema} are substituted by the job.

INSERT OVERWRITE ${catalog}.${schema}.gold_manifest_waterfall
SELECT event_id, version_no, capacity, kills_confirmed, kills_pending, accessible_ops,
       holds_artist, holds_promoter, holds_sponsor, holds_team, holds_venue, holds_total,
       sellable, deal_capacity, variance, CAST(variance_pct AS DECIMAL(9,6)), reconciles, current_timestamp()
FROM stg_waterfall;

INSERT OVERWRITE ${catalog}.${schema}.gold_manifest_issues
SELECT event_id, version_no, check_code, severity, section, `row`, seat, detail, current_timestamp()
FROM stg_issues;
