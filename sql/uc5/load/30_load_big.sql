-- Load the two big standard files straight from the Volume with Spark (one ticketer file per event, one resale file).
-- Everything is read as text and cast here, so money lands as DECIMAL(18,2). Empty cells are NULL.
-- Placeholders ${catalog}, ${schema} and ${source_dir} are substituted by the job. Re-runnable (INSERT OVERWRITE).

INSERT OVERWRITE ${catalog}.${schema}.silver_ticketer_export
SELECT event_id, seat_id, status, CAST(price_level AS BIGINT), CAST(face_price AS DECIMAL(18,2)),
       CAST(sold_price AS DECIMAL(18,2)), CAST(sold_at AS TIMESTAMP), channel,
       _metadata.file_path AS _source_file, current_timestamp() AS _ingested_at,
       CAST(is_accessible AS BOOLEAN), CAST(is_companion AS BOOLEAN)
FROM read_files('${source_dir}/ticketer_export_*.csv', format => 'csv', header => true,
  schema => 'event_id STRING, seat_id STRING, status STRING, price_level STRING, face_price STRING, sold_price STRING, sold_at STRING, channel STRING, is_accessible STRING, is_companion STRING');

INSERT OVERWRITE ${catalog}.${schema}.silver_resale_snapshots
SELECT event_id, CAST(snapshot_at AS TIMESTAMP), section, `row`, CAST(price AS DECIMAL(18,2)), CAST(quantity AS BIGINT),
       _metadata.file_path AS _source_file, current_timestamp() AS _ingested_at
FROM read_files('${source_dir}/resale_snapshots.csv', format => 'csv', header => true,
  schema => 'event_id STRING, snapshot_at STRING, section STRING, `row` STRING, price STRING, quantity STRING');
