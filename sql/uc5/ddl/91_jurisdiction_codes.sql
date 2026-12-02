-- U5-3.2: jurisdiction codes are invented (JUR-A..JUR-F). ALTER only; nothing is dropped. Placeholders ${catalog} and ${schema} are substituted by uc5_setup.

ALTER TABLE ${catalog}.${schema}.silver_events ALTER COLUMN `state` COMMENT 'Jurisdiction code of the venue (invented codes JUR-A..JUR-F; used for resale rules)';
ALTER TABLE ${catalog}.${schema}.gold_jurisdiction_rule ALTER COLUMN state COMMENT 'Jurisdiction code (invented, JUR-A..JUR-F)';
