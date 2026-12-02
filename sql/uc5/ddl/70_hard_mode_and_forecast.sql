-- U5-3: aisle pair on seats, decoy truth, sales pace, forecast, section price signals, allotment reason codes.
-- ALTER / CREATE only; nothing is dropped. Percents DECIMAL(9,6), money DECIMAL(18,2).
-- Placeholders ${catalog} and ${schema} are substituted by the uc5_setup job.

ALTER TABLE ${catalog}.${schema}.silver_seats ADD COLUMNS (
  `aisle_pair_seat_id` STRING COMMENT 'Seat the configuration pairs this one with across an aisle (accessible seat and its companion); blank when not paired'
);

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_decoys (
  event_id STRING NOT NULL COMMENT 'Event the decoy is in',
  decoy_type STRING NOT NULL COMMENT 'aisle_pair | release_on_event_day | pending_then_confirmed | within_tolerance | same_seat_number',
  check_code STRING NOT NULL COMMENT 'Check that must NOT flag it',
  section STRING COMMENT 'Section (blank when not on a seat)',
  `row` STRING COMMENT 'Row (blank when not on a seat)',
  seat STRING COMMENT 'Seat number (blank when not on a seat)',
  description STRING COMMENT 'Why it is valid'
) USING DELTA
COMMENT 'Decoys: valid data that looks like an error. A check that flags one counts as a decoy false positive.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_sales_pace (
  event_id STRING NOT NULL COMMENT 'Event',
  section STRING NOT NULL COMMENT 'Section',
  price_level BIGINT NOT NULL COMMENT 'Price level (scale) the seats are priced at',
  days_out BIGINT NOT NULL COMMENT 'Days before the event the count is taken',
  seats BIGINT COMMENT 'Seats in the cell that can be sold (status available or sold)',
  held_seats BIGINT COMMENT 'Seats in the cell under a hold (not accessible or companion seats)',
  sold_to_date BIGINT COMMENT 'Tickets sold by that many days before the event',
  face_sum DECIMAL(18,2) COMMENT 'Sum of face prices of the sellable seats (for averages)',
  created_at TIMESTAMP COMMENT 'When the row was written'
) USING DELTA
COMMENT 'Gold sales pace: cumulative tickets sold by days-before-event per event, section and price level.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_sellthrough_forecast (
  event_id STRING NOT NULL COMMENT 'Event',
  section STRING NOT NULL COMMENT 'Section',
  price_level BIGINT NOT NULL COMMENT 'Price level',
  days_out BIGINT NOT NULL COMMENT 'Days before the event the forecast is made',
  sold_to_date BIGINT COMMENT 'Tickets sold by then',
  forecast_p50 BIGINT COMMENT 'Final tickets sold, median case',
  forecast_p80 BIGINT COMMENT 'Final tickets sold, cautious case: reached or beaten in 80 percent of outcomes',
  method STRING COMMENT 'ai_forecast | comparables_pace_curve',
  created_at TIMESTAMP COMMENT 'When the forecast was made'
) USING DELTA
COMMENT 'Gold sell-through forecast per event, section and price level at several days-out points.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_price_section_signal (
  event_id STRING NOT NULL COMMENT 'Event',
  section STRING NOT NULL COMMENT 'Section',
  seat_value DECIMAL(9,6) COMMENT 'Seat value of the section from view and distance scores, 0 to 1',
  pace_ratio DECIMAL(9,6) COMMENT 'Sold to date divided by what sections of similar value are selling',
  resale_ratio DECIMAL(9,6) COMMENT 'Resale price divided by face price',
  score DECIMAL(9,6) COMMENT 'Combined signal: negative = priced too high, positive = priced too low',
  direction STRING COMMENT 'decrease | increase | none',
  change_pct DECIMAL(9,6) COMMENT 'Suggested price change for the section before guardrails, percent',
  reason_codes STRING COMMENT 'Comma-separated reason codes',
  created_at TIMESTAMP COMMENT 'When the signal was made'
) USING DELTA
COMMENT 'Gold price signal per event and section; the level prices are built from these.';

ALTER TABLE ${catalog}.${schema}.gold_price_recommendation ADD COLUMNS (
  `current_face` DECIMAL(18,2) COMMENT 'Face price of the level today',
  `change_pct` DECIMAL(9,6) COMMENT 'Recommended change from the current face price, percent',
  `days_out` BIGINT COMMENT 'Days before the event the recommendation is made'
);

ALTER TABLE ${catalog}.${schema}.gold_allotment_recommendation ADD COLUMNS (
  `max_price` DECIMAL(18,2) COMMENT 'Highest price a partner may charge (jurisdiction cap)',
  `reason_codes` STRING COMMENT 'Comma-separated reason codes',
  `seats_left` BIGINT COMMENT 'Sellable seats still unsold at decision time',
  `days_out` BIGINT COMMENT 'Days before the event the recommendation is made'
);

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_sales_daily (
  event_id STRING NOT NULL COMMENT 'Event',
  price_level BIGINT NOT NULL COMMENT 'Price level',
  day_idx BIGINT NOT NULL COMMENT 'Days since the on-sale date (0 = on-sale day)',
  sold BIGINT COMMENT 'Tickets sold that day (not accessible or companion seats)',
  last_idx BIGINT COMMENT 'Days between on-sale and the event',
  created_at TIMESTAMP COMMENT 'When the row was written'
) USING DELTA
COMMENT 'Gold daily sales per event and price level, zero-filled; input of ai_forecast.';

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.gold_ai_forecast_raw (
  event_id STRING COMMENT 'Event',
  price_level BIGINT COMMENT 'Price level',
  day_idx BIGINT COMMENT 'Days since the on-sale date',
  y_forecast DOUBLE COMMENT 'Forecast tickets sold that day (model output, kept as the model returns it)',
  y_lower DOUBLE COMMENT 'Lower bound (20th percentile)',
  y_upper DOUBLE COMMENT 'Upper bound (80th percentile)',
  days_out BIGINT COMMENT 'Days before the event the forecast was made'
) USING DELTA PARTITIONED BY (days_out)
COMMENT 'Raw ai_forecast output from the SQL warehouse; uc5_forecast turns it into gold_sellthrough_forecast.';

ALTER TABLE ${catalog}.${schema}.eval_results ADD COLUMNS (
  `metric_value` DECIMAL(18,6) COMMENT 'Metric for rows that are not a recall/precision pair (MAPE as a fraction, coverage, counts)',
  `detail` STRING COMMENT 'Method and notes for the row'
);
