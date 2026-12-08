-- U1-4a.5: invoice PDFs. Parsed documents (header), trusted lines, the doc review queue, and the generator truth for the PDFs. CREATE only (no drops).
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_invoice_docs (
  doc_file STRING NOT NULL COMMENT 'PDF file name in the Volume',
  doc_kind STRING COMMENT 'station (spot list) or digital (line items)',
  invoice_id STRING COMMENT 'Invoice number as printed',
  order_ref STRING COMMENT 'Order reference as printed',
  period_start DATE, period_end DATE,
  total_amount DECIMAL(18,2) COMMENT 'Total as printed',
  commission_pct DECIMAL(9,6),
  header_source STRING COMMENT 'JSON of the header strings exactly as copied from the page',
  read_path STRING COMMENT 'ai_parse_document, or the Free Edition fallback label',
  tier STRING COMMENT 'LLM tier that produced the accepted reply',
  parsed_at TIMESTAMP
) USING DELTA COMMENT 'Invoice PDFs that passed every check (provenance, number and date normalisation, line amounts, line sum).';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_invoice_doc_lines (
  doc_file STRING NOT NULL,
  line_no INT NOT NULL,
  invoice_id STRING,
  order_line_id STRING COMMENT 'Order line as printed on the PDF line (station: the order reference)',
  spot_id STRING,
  air_ts TIMESTAMP,
  units DECIMAL(18,4),
  rate DECIMAL(18,6) COMMENT 'Rate as printed: per spot (station) or CPM (digital)',
  amount DECIMAL(18,2),
  source_text STRING COMMENT 'The strings copied from the page for this line, joined by |',
  checks_passed BOOLEAN NOT NULL COMMENT 'true only after provenance, normalisation, amount and total checks; L13 uses only true rows'
) USING DELTA COMMENT 'Lines read from invoice PDFs.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_doc_review_queue (
  doc_file STRING NOT NULL,
  reason STRING NOT NULL COMMENT 'provenance_or_schema_failed, unparseable_value, line_amount_mismatch, total_mismatch',
  detail STRING,
  read_path STRING,
  queued_at TIMESTAMP
) USING DELTA COMMENT 'PDFs that need a person: never turned into findings.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_pdf_planted (
  doc_file STRING, kind STRING COMMENT 'rate_diff, extra_spots, total_mismatch, decoy', invoice_id STRING, order_line_id STRING, invoice_period STRING,
  expected_gap_amt DOUBLE, expect STRING COMMENT 'finding, review_queue or none', note STRING
) USING DELTA COMMENT 'Generator truth for planted PDF cases and decoys.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_pdf_docs (
  file STRING, kind STRING, layout STRING, invoice_id STRING, order_ref STRING, period_start STRING, period_end STRING, total DOUBLE, n_lines INT
) USING DELTA COMMENT 'Generator truth: printed header values per PDF.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_pdf_lines (
  file STRING, line_no INT, order_line_id STRING, spot_id STRING, air_ts STRING, units DOUBLE, rate DOUBLE, amount DOUBLE, source_kind STRING
) USING DELTA COMMENT 'Generator truth: printed lines per PDF.';
