-- One row per LLM call attempt (core.llm.CallLog): tokens, latency, outcome, est_dbu and est_cost (USD = est_dbu x dbu_usd). CREATE only.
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
  est_cost DECIMAL(18,6) COMMENT 'USD, null while rates are not filled in',
  request_id STRING,
  est_dbu DECIMAL(18,6) COMMENT 'Estimated DBU: tokens x llm_rates (DBU per 1M tokens)'
) USING DELTA COMMENT 'LLM call log for UC1 features.';
