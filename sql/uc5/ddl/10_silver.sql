-- UC5 silver layer: one table per intake template (typed, validated rows).
-- Generated from src/uc5_venue_studio/templates/*.yaml; money is DECIMAL(18,2), scores DECIMAL(9,4),
-- coordinates DECIMAL(18,4). _source_file / _ingested_at carry lineage.
-- Placeholders ${catalog} and ${schema} are substituted by the uc5_setup job.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_seats (
  `venue_id` STRING NOT NULL COMMENT 'Venue identifier',
  `configuration_id` STRING NOT NULL COMMENT 'Seating configuration (end stage, in the round, center ice)',
  `section` STRING NOT NULL COMMENT 'Section name or number',
  `row` STRING NOT NULL COMMENT 'Row label',
  `seat_number` BIGINT NOT NULL COMMENT 'Seat number within the row',
  `seat_id` STRING NOT NULL COMMENT 'Unique seat key used by the ticketer and the manifest',
  `x` DECIMAL(18,4) COMMENT 'Seat x position on the venue map',
  `y` DECIMAL(18,4) COMMENT 'Seat y position on the venue map',
  `is_accessible` BOOLEAN COMMENT 'True for an accessible (ADA) seat',
  `is_companion` BOOLEAN COMMENT 'True for a companion seat next to an accessible seat',
  `view_score` DECIMAL(9,4) COMMENT 'Quality of the view (higher is better)',
  `distance_score` DECIMAL(9,4) COMMENT 'Closeness to the stage or court (higher is closer)',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver seats: validated rows from the seats template.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_ticketer_export (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `seat_id` STRING NOT NULL COMMENT 'Seat key (matches seats.seat_id)',
  `status` STRING NOT NULL COMMENT 'Seat state in the ticketing system',
  `price_level` BIGINT COMMENT 'Price level (scale) the seat is priced at',
  `face_price` DECIMAL(18,2) COMMENT 'Face price of the seat',
  `sold_price` DECIMAL(18,2) COMMENT 'Price the ticket sold at (blank if unsold)',
  `sold_at` TIMESTAMP COMMENT 'When the ticket sold (blank if unsold)',
  `channel` STRING COMMENT 'Sales channel',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver ticketer_export: validated rows from the ticketer_export template.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_kill_sheet (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `section` STRING NOT NULL COMMENT 'Section the kill applies to',
  `row` STRING NOT NULL COMMENT 'Row the kill applies to',
  `seat_from` BIGINT NOT NULL COMMENT 'First seat number in the killed range',
  `seat_to` BIGINT NOT NULL COMMENT 'Last seat number in the killed range',
  `reason` STRING NOT NULL COMMENT 'Why the seats are killed',
  `status` STRING NOT NULL COMMENT 'Whether the kill is confirmed',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver kill_sheet: validated rows from the kill_sheet template.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_holds (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `party` STRING NOT NULL COMMENT 'Who holds the seats',
  `section` STRING NOT NULL COMMENT 'Section held',
  `row` STRING NOT NULL COMMENT 'Row held',
  `seat_from` BIGINT NOT NULL COMMENT 'First seat number in the held range',
  `seat_to` BIGINT NOT NULL COMMENT 'Last seat number in the held range',
  `release_date` DATE COMMENT 'Date the hold is released back to sale',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver holds: validated rows from the holds template.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_resale_snapshots (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `snapshot_at` TIMESTAMP NOT NULL COMMENT 'When the resale listings were captured',
  `section` STRING NOT NULL COMMENT 'Section of the listing',
  `row` STRING COMMENT 'Row of the listing',
  `price` DECIMAL(18,2) NOT NULL COMMENT 'Asking price per ticket',
  `quantity` BIGINT COMMENT 'Number of tickets in the listing',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver resale_snapshots: validated rows from the resale_snapshots template.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_deal_sheet (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `deal_capacity` BIGINT COMMENT 'Capacity the deal with the artist or team is built on',
  `scale_levels` BIGINT COMMENT 'Number of price levels (scales) in the deal',
  `min_price` DECIMAL(18,2) COMMENT 'Lowest face price allowed by the deal',
  `max_price` DECIMAL(18,2) COMMENT 'Highest face price allowed by the deal',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver deal_sheet: validated rows from the deal_sheet template.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_events (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `venue_id` STRING NOT NULL COMMENT 'Venue the event is in',
  `configuration_id` STRING NOT NULL COMMENT 'Seating configuration used',
  `category` STRING NOT NULL COMMENT 'Kind of event',
  `event_date` DATE NOT NULL COMMENT 'Date of the event',
  `on_sale_date` DATE COMMENT 'Date tickets go on sale',
  `state` STRING COMMENT 'Two-letter US state of the venue (used for resale rules)',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver events: validated rows from the events template.';
