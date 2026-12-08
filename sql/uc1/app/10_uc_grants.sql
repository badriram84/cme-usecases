-- Unity Catalog grants for the Revenue Review app's service principal (${principal}): read what the screens and the card builder read, append to llm_calls.
-- No ALL PRIVILEGES, no schema-wide SELECT, no CREATE. Re-runnable. Placeholders ${catalog}, ${schema}, ${principal} are filled by uc1_app_grants.
GRANT USE CATALOG ON CATALOG ${catalog} TO ${principal};
GRANT USE SCHEMA ON SCHEMA ${catalog}.${schema} TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_findings_priority TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_gap_findings TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_revenue_ledger TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_orders TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_as_run TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_invoices TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_payments TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.ref_clause_library TO ${principal};
GRANT SELECT, MODIFY ON TABLE ${catalog}.${schema}.llm_calls TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_invoice_doc_lines TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_doc_review_queue TO ${principal};
