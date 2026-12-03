-- Append the staged LLM call log (stg_llm_calls, made by core.llm.CallLog.flush). est_cost is cast to DECIMAL(18,6) here.
INSERT INTO ${catalog}.${schema}.llm_calls
SELECT ts, feature, tier, model, attempt, tokens_in, tokens_out, latency_ms, outcome, CAST(est_cost AS DECIMAL(18,6)), request_id
FROM stg_llm_calls;
