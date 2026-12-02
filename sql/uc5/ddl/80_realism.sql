-- U5-3 realism: guardrail truth, unclamped section change, kill status 'released', note on the unkill decoy.
-- ALTER / CREATE only; nothing is dropped. Percents DECIMAL(9,6). Placeholders ${catalog} and ${schema} are substituted by uc5_setup.

CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_guardrail_planted (
  event_id STRING NOT NULL COMMENT 'Event the guardrail scenario is planted in',
  guardrail STRING NOT NULL COMMENT 'step_cap | jurisdiction_cap | deal_floor | ada_parity',
  section STRING COMMENT 'Section (blank when the scenario is on a price level)',
  price_level BIGINT COMMENT 'Price level (only for ada_parity)',
  description STRING COMMENT 'What was planted'
) USING DELTA
COMMENT 'Guardrail scenarios planted on purpose: the named guardrail must fire here, and nowhere it should not.';

ALTER TABLE ${catalog}.${schema}.gold_price_section_signal ADD COLUMNS (
  `raw_change_pct` DECIMAL(9,6) COMMENT 'Change the signal asked for before any guardrail, percent',
  `current_face` DECIMAL(18,2) COMMENT 'Average face price of the section today',
  `recommended_face` DECIMAL(18,2) COMMENT 'Average face price after the guardrails',
  `days_out` BIGINT COMMENT 'Days before the event the signal is made'
);

ALTER TABLE ${catalog}.${schema}.truth_decoys ALTER COLUMN decoy_type COMMENT 'aisle_pair | release_on_event_day | unkill | within_tolerance | same_seat_number';
