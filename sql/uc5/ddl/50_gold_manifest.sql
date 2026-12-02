-- U5-2: manifest engine outputs. One waterfall row and any number of issue rows per event and manifest version.
-- Counts are BIGINT, percents DECIMAL(9,6). Placeholders ${catalog} and ${schema} are substituted by the uc5_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_manifest_waterfall (
  event_id STRING NOT NULL COMMENT 'Event',
  version_no BIGINT NOT NULL COMMENT 'Manifest version the numbers are for (1 = built from the source sheets)',
  capacity BIGINT COMMENT 'Seats in the configuration',
  kills_confirmed BIGINT COMMENT 'Seats under a confirmed kill',
  kills_pending BIGINT COMMENT 'Seats under a pending kill (never sellable, tracked apart from confirmed kills)',
  accessible_ops BIGINT COMMENT 'Accessible, companion and operational seats',
  holds_artist BIGINT COMMENT 'Seats held by the artist',
  holds_promoter BIGINT COMMENT 'Seats held by the promoter',
  holds_sponsor BIGINT COMMENT 'Seats held by sponsors',
  holds_team BIGINT COMMENT 'Seats held by the team',
  holds_venue BIGINT COMMENT 'Seats held by the venue',
  holds_total BIGINT COMMENT 'All held seats',
  sellable BIGINT COMMENT 'capacity - kills_confirmed - kills_pending - accessible_ops - holds_total',
  deal_capacity BIGINT COMMENT 'Capacity the deal is built on',
  variance BIGINT COMMENT 'sellable - deal_capacity',
  variance_pct DECIMAL(9,6) COMMENT 'variance as a percent of deal_capacity',
  reconciles BOOLEAN COMMENT 'true when the waterfall adds up exactly',
  created_at TIMESTAMP COMMENT 'When the row was written'
) USING DELTA
COMMENT 'Gold manifest waterfall: how the capacity of each event turns into sellable seats.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_manifest_issues (
  event_id STRING NOT NULL COMMENT 'Event',
  version_no BIGINT NOT NULL COMMENT 'Manifest version the issue was found in',
  check_code STRING NOT NULL COMMENT 'M1..M10',
  severity STRING COMMENT 'error | warn',
  section STRING COMMENT 'Section (blank when the issue is not on a seat)',
  `row` STRING COMMENT 'Row (blank when the issue is not on a seat)',
  seat BIGINT COMMENT 'Seat number of the first seat involved',
  detail STRING COMMENT 'What is wrong, in words',
  created_at TIMESTAMP COMMENT 'When the issue was found'
) USING DELTA
COMMENT 'Gold manifest issues: one row per problem the checks M1-M10 found.';
