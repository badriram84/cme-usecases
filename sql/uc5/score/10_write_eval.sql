-- Append one scoring run to eval_results from the staged frame stg_eval (made by the uc5_score_manifest job).
-- Ratios are cast to DECIMAL(9,6) here. Placeholders ${catalog} and ${schema} are substituted by the job.

INSERT INTO ${catalog}.${schema}.eval_results
SELECT current_timestamp() AS run_ts, suite, code, planted, found, true_positives,
       CAST(recall AS DECIMAL(9,6)), CAST(precision AS DECIMAL(9,6)), target_met
FROM stg_eval;
