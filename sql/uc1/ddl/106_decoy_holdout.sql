-- U1-4a.1: held-out decoys (written blind, scored once) are marked holdout. ALTER only; nothing is dropped.
ALTER TABLE ${catalog}.${schema}.truth_decoys_planted ADD COLUMNS (holdout BOOLEAN COMMENT 'true = held-out blind decoy: excluded from the main decoy suites, scored in the holdout suite');
