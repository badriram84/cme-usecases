-- Recompute the waterfall identity from the stored columns (not from the engine's own flag): every event must add up exactly.
-- Returns one row: events, events that reconcile. Placeholders ${catalog} and ${schema} are substituted by the job.

SELECT COUNT(*) AS events,
       SUM(CASE WHEN capacity - kills_confirmed - kills_pending - accessible_ops - holds_total = sellable
                 AND holds_total = holds_artist + holds_promoter + holds_sponsor + holds_team + holds_venue
                THEN 1 ELSE 0 END) AS reconciled
FROM ${catalog}.${schema}.gold_manifest_waterfall
WHERE version_no = 1
