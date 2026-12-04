-- LLM usage by feature and tier from llm_calls (the app writes its own calls there). Placeholders ${catalog}, ${schema}.
SELECT feature, tier, count(*) AS calls, SUM(tokens_in) AS tokens_in, SUM(tokens_out) AS tokens_out, CAST(AVG(latency_ms) AS INT) AS avg_latency_ms,
       CAST(SUM(est_dbu) AS DOUBLE) AS est_dbu, CAST(SUM(est_cost) AS DOUBLE) AS est_cost
FROM ${catalog}.${schema}.llm_calls GROUP BY feature, tier ORDER BY feature, tier;
