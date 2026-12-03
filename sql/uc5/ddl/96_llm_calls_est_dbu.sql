-- U1-4a.1: estimated DBU per call (est_cost stays USD = est_dbu x dbu_usd). ALTER only; nothing is dropped.
ALTER TABLE ${catalog}.${schema}.llm_calls ADD COLUMNS (est_dbu DECIMAL(18,6) COMMENT 'Estimated DBU for the call: tokens x llm_rates (DBU per 1M tokens); null while rates are not filled in');
