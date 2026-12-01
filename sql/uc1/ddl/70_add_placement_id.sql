-- delivery_1p now has one row per day per placement of an ad server line: add placement_id.
-- ALTER only, no drops. Added as a nullable column (existing rows have no placement); the
-- template and the loader require it. Placeholders ${catalog} and ${schema} are substituted by the job. Safe to re-run: the job skips an ADD COLUMN whose column already exists.

ALTER TABLE ${catalog}.${schema}.silver_delivery_1p ADD COLUMN placement_id STRING COMMENT 'Placement within the ad server line; (date, ad_server_line_id, placement_id) is the key';
