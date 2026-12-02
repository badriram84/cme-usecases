-- U5-3.2: event context as a real input (what a pricing team knows in advance). CREATE only; nothing is dropped. team_form is a ratio: DECIMAL(9,6). Placeholders ${catalog} and ${schema} are substituted by uc5_setup.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.silver_event_context (
  `event_id` STRING NOT NULL COMMENT 'Event identifier',
  `dow` STRING NOT NULL COMMENT 'Day of the week of the event (mon..sun)',
  `month` BIGINT NOT NULL COMMENT 'Calendar month of the event (1-12)',
  `team_form` DECIMAL(9,6) COMMENT 'Home team win rate over its last games before the event (0-1); blank for concerts and family shows',
  `competing` BOOLEAN NOT NULL COMMENT 'A big event in the city within one day of this one',
  `weather` BOOLEAN NOT NULL COMMENT 'Weather forecast flag for the event day (bad weather expected)',
  `artist_tier` STRING COMMENT 'Artist draw tier for concerts (A strongest); blank for other events',
  _source_file STRING COMMENT 'File the row came from',
  _ingested_at TIMESTAMP COMMENT 'When the row was loaded'
) USING DELTA
COMMENT 'Silver event_context: validated rows from the event_context template. Known before the event; never holds planted gaps.';
