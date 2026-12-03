-- Unity Catalog grants for the Manifest Studio app's service principal (${principal}): read what the screens show, append to llm_calls, nothing else.
-- No ALL PRIVILEGES, no schema-wide SELECT, no CREATE. Re-runnable. Placeholders ${catalog}, ${schema}, ${principal} are filled by uc5_app_grants.
GRANT USE CATALOG ON CATALOG ${catalog} TO ${principal};
GRANT USE SCHEMA ON SCHEMA ${catalog}.${schema} TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_events TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_deal_sheet TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.silver_event_context TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_manifest_issues TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_price_section_signal TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_price_recommendation TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_sales_pace TO ${principal};
GRANT SELECT ON TABLE ${catalog}.${schema}.gold_allotment_recommendation TO ${principal};
GRANT SELECT, MODIFY ON TABLE ${catalog}.${schema}.llm_calls TO ${principal};
