-- U5-2: accessible/companion flags on the ticketer export and the accessible flag on holds (manifest checks M4 and M9).
-- ALTER only; nothing is dropped. The new columns sit after _ingested_at, so loads name their columns.
-- Placeholders ${catalog} and ${schema} are substituted by the uc5_setup job (a re-run skips columns that exist).

ALTER TABLE ${catalog}.${schema}.silver_ticketer_export ADD COLUMNS (
  `is_accessible` BOOLEAN COMMENT 'Accessible seat flag as the ticketing system carries it for this event',
  `is_companion` BOOLEAN COMMENT 'Companion seat flag as the ticketing system carries it for this event'
);

ALTER TABLE ${catalog}.${schema}.silver_holds ADD COLUMNS (
  `accessible_flag` BOOLEAN COMMENT 'True when the held range includes accessible seats and the hold carries the accessible flag'
);
