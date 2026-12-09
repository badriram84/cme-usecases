-- Write the parsed PDFs: headers, trusted lines, the review queue. Reads the temp views stg_docs, stg_doc_lines, stg_doc_queue made by uc1_doc_parse.
-- Re-runnable: the three tables are replaced for the files read in this run. Placeholders ${catalog}, ${schema}.
DELETE FROM ${catalog}.${schema}.silver_invoice_docs;
DELETE FROM ${catalog}.${schema}.silver_invoice_doc_lines;
DELETE FROM ${catalog}.${schema}.silver_doc_review_queue;
INSERT INTO ${catalog}.${schema}.silver_invoice_docs
SELECT doc_file, doc_kind, invoice_id, order_ref, CAST(period_start AS DATE), CAST(period_end AS DATE), CAST(total_amount AS DECIMAL(18,2)),
       CAST(commission_pct AS DECIMAL(9,6)), header_source, read_path, tier, current_timestamp() FROM stg_docs;
INSERT INTO ${catalog}.${schema}.silver_invoice_doc_lines
SELECT doc_file, line_no, invoice_id, order_line_id, spot_id, air_ts, CAST(units AS DECIMAL(18,4)), CAST(rate AS DECIMAL(18,6)),
       CAST(amount AS DECIMAL(18,2)), source_text, checks_passed, read_by FROM stg_doc_lines;
INSERT INTO ${catalog}.${schema}.silver_doc_review_queue
SELECT doc_file, reason, detail, read_path, current_timestamp() FROM stg_doc_queue;
