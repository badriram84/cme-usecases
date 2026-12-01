-- UC5 CHECK constraints, added after the tables exist (not supported inside CREATE TABLE).
-- The uc5_setup job skips quietly any constraint that already exists.
-- Placeholders ${catalog} and ${schema} are substituted by the job.

ALTER TABLE ${catalog}.${schema}.gold_allotment_recommendation ADD CONSTRAINT allotment_action_ck
  CHECK (action IN ('hold', 'rescale', 'release_holds', 'allot_partner'));
