-- Doc review queue for the Ledger summary: PDFs that failed a check (never findings), by reason. Placeholders ${catalog}, ${schema}.
SELECT reason, COUNT(*) AS n FROM ${catalog}.${schema}.silver_doc_review_queue GROUP BY reason ORDER BY n DESC;
