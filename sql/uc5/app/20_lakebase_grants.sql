-- Lakebase (Postgres) grants for the Manifest Studio app's role (${role}) on schema ${schema}. Re-runnable.
-- Read-only on reference data; insert-only on the version tables (the app creates versions, never edits or deletes one) and on price_decisions.
GRANT USAGE ON SCHEMA ${schema} TO ${role};
GRANT SELECT ON ${schema}.venue, ${schema}.configuration, ${schema}.section, ${schema}.seat, ${schema}.event TO ${role};
GRANT SELECT, INSERT ON ${schema}.manifest, ${schema}.manifest_version, ${schema}.manifest_seat, ${schema}.price_level TO ${role};
GRANT SELECT, INSERT ON ${schema}.price_decisions, ${schema}.app_diagnostics TO ${role};
GRANT USAGE ON SEQUENCE ${schema}.manifest_manifest_id_seq, ${schema}.manifest_version_version_id_seq, ${schema}.price_decisions_decision_id_seq, ${schema}.app_diagnostics_diag_id_seq TO ${role};
