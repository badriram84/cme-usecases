-- Append one scoring run to eval_results from the staged frame stg_eval (made by the uc5_score job).
-- Ratios are cast to DECIMAL(9,6), metric values to DECIMAL(18,6), here in SQL. Placeholders ${catalog} and ${schema}.

INSERT INTO ${catalog}.${schema}.eval_results
SELECT current_timestamp() AS run_ts, suite, code, planted, found, true_positives,
       CAST(recall AS DECIMAL(9,6)), CAST(precision AS DECIMAL(9,6)), target_met,
       CAST(metric_value AS DECIMAL(18,6)), detail
FROM stg_eval;
