-- Replace the PDF truth tables with this run's generator output (temp views stg_pdf_planted, stg_pdf_docs, stg_pdf_lines). Placeholders ${catalog}, ${schema}.
DELETE FROM ${catalog}.${schema}.truth_pdf_planted;
INSERT INTO ${catalog}.${schema}.truth_pdf_planted SELECT file, kind, invoice_id, order_line_id, invoice_period, expected_gap_amt, expect, note FROM stg_pdf_planted;
DELETE FROM ${catalog}.${schema}.truth_pdf_docs;
INSERT INTO ${catalog}.${schema}.truth_pdf_docs SELECT * FROM stg_pdf_docs;
DELETE FROM ${catalog}.${schema}.truth_pdf_lines;
INSERT INTO ${catalog}.${schema}.truth_pdf_lines SELECT * FROM stg_pdf_lines;
