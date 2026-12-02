-- U5-3.3: pricing oracle from the generator's value model (sampling noise off). Synthetic data only.
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.truth_pricing_oracle (
  event_id STRING NOT NULL COMMENT 'Event',
  section_id STRING NOT NULL COMMENT 'Section',
  face_price DECIMAL(18,2) COMMENT 'Average face price of the section',
  true_value_price DECIMAL(18,2) COMMENT 'Price at which the demand model (sampling noise off) puts the section at par',
  gap_pct DECIMAL(9,6) COMMENT 'true value / face - 1, percent; negative = over-priced',
  gap_source STRING COMMENT 'planted | value_drift'
) USING DELTA
COMMENT 'Pricing truth from the generator value model: planted gaps plus lasting section demand shifts. Never read by pricing code.';
