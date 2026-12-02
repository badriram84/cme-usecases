-- Append one scoring run to eval_results from the staged frame stg_eval (made by the uc1_score job).
-- Amounts are cast to DECIMAL(18,2) and ratios to DECIMAL(9,6) here. Placeholders ${catalog} and ${schema} are substituted by the job.

INSERT INTO ${catalog}.${schema}.eval_results
SELECT current_timestamp() AS run_ts, code, planted, found, true_positives,
       CAST(recall AS DECIMAL(9,6)), CAST(precision AS DECIMAL(9,6)),
       CAST(amount_planted AS DECIMAL(18,2)), CAST(amount_found AS DECIMAL(18,2))
FROM stg_eval;
