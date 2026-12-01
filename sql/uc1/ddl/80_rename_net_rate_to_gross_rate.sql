-- orders.net_rate is really the gross rate (before agency commission): rename to gross_rate.
-- RENAME COLUMN needs Delta column mapping, enabled first (metadata only, no data is rewritten).
-- ALTER only, no drops. Placeholders ${catalog} and ${schema} are substituted by the job.
-- Re-running: the rename is skipped by the job once net_rate no longer exists.

ALTER TABLE ${catalog}.${schema}.silver_orders SET TBLPROPERTIES (
  'delta.columnMapping.mode' = 'name',
  'delta.minReaderVersion' = '2',
  'delta.minWriterVersion' = '5'
);

ALTER TABLE ${catalog}.${schema}.silver_orders RENAME COLUMN net_rate TO gross_rate;

ALTER TABLE ${catalog}.${schema}.silver_orders ALTER COLUMN gross_rate COMMENT 'Gross rate (before agency commission) as defined by rate_type';
