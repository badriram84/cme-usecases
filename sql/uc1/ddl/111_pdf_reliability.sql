-- U1-4a.6: every LLM call carries the run that made it (docs suite is scored by run_id), and every PDF line records how it was read.
ALTER TABLE ${catalog}.${schema}.llm_calls ADD COLUMNS (run_id STRING COMMENT 'Job run that made the call (uc1_doc_parse: one id per run)');
ALTER TABLE ${catalog}.${schema}.silver_invoice_doc_lines ADD COLUMNS (read_by STRING COMMENT 'How the line was read: table_code, llm_small or llm_mid');
