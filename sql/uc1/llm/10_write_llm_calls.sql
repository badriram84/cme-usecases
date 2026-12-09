-- Append the staged LLM call log (stg_llm_calls, made by core.llm.CallLog.flush). est_cost is USD (= est_dbu x dbu_usd), cast to DECIMAL(18,6) here.
-- ${est_dbu_col} / ${est_dbu_sel} are filled by flush only when llm_calls has the est_dbu column (sql/uc1/ddl/109_llm_calls.sql).
INSERT INTO ${catalog}.${schema}.llm_calls (ts, feature, tier, model, attempt, tokens_in, tokens_out, latency_ms, outcome, est_cost, request_id${est_dbu_col}${run_id_col})
SELECT ts, feature, tier, model, attempt, tokens_in, tokens_out, latency_ms, outcome, CAST(est_cost AS DECIMAL(18,6)), request_id${est_dbu_sel}${run_id_sel}
FROM stg_llm_calls;
