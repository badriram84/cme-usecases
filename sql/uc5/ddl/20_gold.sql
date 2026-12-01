-- UC5 gold layer: recommendations (price levels, allotments) and jurisdiction rules.
-- Money is DECIMAL(18,2), scores DECIMAL(9,4), percents DECIMAL(9,6). Allowed values are in column comments;
-- gold_allotment_recommendation.action is also enforced by a CHECK in 30_constraints.sql.
-- Placeholders ${catalog} and ${schema} are substituted by the uc5_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_price_recommendation (
  event_id STRING NOT NULL COMMENT 'Event the recommendation is for',
  price_level BIGINT NOT NULL COMMENT 'Price level (scale) number',
  recommended_face DECIMAL(18,2) COMMENT 'Recommended face price for the level',
  all_in_price DECIMAL(18,2) COMMENT 'Recommended price including fees (what the fan sees)',
  max_price DECIMAL(18,2) COMMENT 'Highest price allowed for the level (deal and jurisdiction)',
  seats_at_price BIGINT COMMENT 'Number of seats at this price level',
  `floor` DECIMAL(18,2) COMMENT 'Lowest price the guardrails allow for the level',
  `ceiling` DECIMAL(18,2) COMMENT 'Highest price the guardrails allow for the level',
  reason_codes STRING COMMENT 'Comma-separated codes explaining the recommendation',
  created_at TIMESTAMP COMMENT 'When the recommendation was created'
) USING DELTA
COMMENT 'Gold price recommendation: one row per event per price level. Proposals only; a person approves.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_allotment_recommendation (
  event_id STRING NOT NULL COMMENT 'Event the recommendation is for',
  section STRING NOT NULL COMMENT 'Section the action applies to',
  action STRING NOT NULL COMMENT 'hold | rescale | release_holds | allot_partner',
  qty BIGINT COMMENT 'Number of seats the action covers',
  floor_price DECIMAL(18,2) COMMENT 'Lowest price to sell the seats at',
  by_date DATE COMMENT 'Date the action should be done by',
  expected_unsold_p50 BIGINT COMMENT 'Seats expected unsold, median forecast',
  expected_unsold_p80 BIGINT COMMENT 'Seats expected unsold, 80th percentile forecast',
  rationale STRING COMMENT 'Plain-English reason',
  created_at TIMESTAMP COMMENT 'When the recommendation was created'
) USING DELTA
COMMENT 'Gold allotment recommendation: one row per event, section and action. Proposals only; a person approves.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_jurisdiction_rule (
  state STRING NOT NULL COMMENT 'Two-letter US state',
  resale_markup_cap_pct DECIMAL(9,6) COMMENT 'Maximum resale markup over original price, percent (blank = no cap)',
  fee_cap_pct DECIMAL(9,6) COMMENT 'Maximum fees as a percent of ticket price (blank = no cap)',
  all_in_required BOOLEAN COMMENT 'True if prices must be shown all-in (blank = unknown)',
  notes STRING COMMENT 'Source and caveats; example rows must be verified before use'
) USING DELTA
COMMENT 'Gold jurisdiction rules: resale and fee limits by state. Example rows only - verify before use.';
