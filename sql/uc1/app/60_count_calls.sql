-- llm_calls rows of one request prefix (smoke check). Placeholders ${catalog}, ${schema}, ${prefix}.
SELECT count(*) AS n, SUM(tokens_in) AS tokens_in, SUM(tokens_out) AS tokens_out, CAST(SUM(est_dbu) AS DOUBLE) AS est_dbu, CAST(SUM(est_cost) AS DOUBLE) AS est_cost
FROM ${catalog}.${schema}.llm_calls WHERE request_id LIKE '${prefix}%';
