-- Lakebase (Postgres) grants for the Revenue Review app's role (${role}) on schema ${schema}. Re-runnable.
-- Insert-only on decisions, draft versions and diagnostics; UPDATE only on review_case_state; no DELETE anywhere.
GRANT USAGE ON SCHEMA ${schema} TO ${role};
GRANT SELECT, INSERT, UPDATE ON ${schema}.review_case_state TO ${role};
GRANT SELECT, INSERT ON ${schema}.review_decisions, ${schema}.draft_versions, ${schema}.app_diagnostics TO ${role};
GRANT USAGE ON SEQUENCE ${schema}.review_decisions_decision_id_seq, ${schema}.app_diagnostics_diag_id_seq TO ${role};
