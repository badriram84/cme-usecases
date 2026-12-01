-- Load config/uc5/jurisdictions.yaml (staged by the uc5_setup job as temp view stg_jurisdictions)
-- into gold_jurisdiction_rule. Percents are cast to DECIMAL(9,6) here, in SQL. Re-runnable.
-- Placeholders ${catalog} and ${schema} are substituted by the job.

INSERT OVERWRITE ${catalog}.${schema}.gold_jurisdiction_rule
SELECT
  state,
  CAST(resale_markup_cap_pct AS DECIMAL(9,6)) AS resale_markup_cap_pct,
  CAST(fee_cap_pct AS DECIMAL(9,6)) AS fee_cap_pct,
  all_in_required,
  notes
FROM stg_jurisdictions;
