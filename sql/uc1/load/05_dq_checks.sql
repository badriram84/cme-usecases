-- Silver data-quality checks, run by uc1_generate on the staged frames BEFORE the silver load.
-- Each statement returns (check_name, bad_rows); any bad_rows > 0 fails the batch and nothing is loaded.
-- Placeholders: none (reads the temp views stg_<table>).

SELECT 'delivery_1p.placement_id is null' AS check_name, COUNT(*) AS bad_rows
FROM stg_delivery_1p
WHERE placement_id IS NULL;
