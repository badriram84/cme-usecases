-- One row per LLM call attempt (core.llm.CallLog): feature, tier, model, tokens, latency, outcome, est_cost (null while llm_rates are not filled in).
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.llm_calls (
  ts TIMESTAMP,
  feature STRING,
  tier STRING,
  model STRING,
  attempt INT,
  tokens_in INT,
  tokens_out INT,
  latency_ms INT,
  outcome STRING,
  est_cost DECIMAL(18,6),
  request_id STRING
);
