-- UC5 operational store (Postgres / Lakebase), part 1: the venue and its seats.
-- Synthetic data only. Money is NUMERIC(18,2), scores NUMERIC(9,4), coordinates NUMERIC(18,4).

CREATE TABLE venue (
  venue_id text PRIMARY KEY,
  name text NOT NULL,
  state char(2),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE configuration (
  configuration_id text PRIMARY KEY,
  venue_id text NOT NULL REFERENCES venue (venue_id),
  name text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX configuration_venue_idx ON configuration (venue_id);

CREATE TABLE section (
  section_id bigserial PRIMARY KEY,
  configuration_id text NOT NULL REFERENCES configuration (configuration_id),
  name text NOT NULL,
  UNIQUE (configuration_id, name)
);

CREATE TABLE seat (
  seat_id text PRIMARY KEY,
  configuration_id text NOT NULL REFERENCES configuration (configuration_id),
  section_id bigint NOT NULL REFERENCES section (section_id),
  row_label text NOT NULL,
  seat_number integer NOT NULL,
  x numeric(18,4),
  y numeric(18,4),
  is_accessible boolean NOT NULL DEFAULT false,
  is_companion boolean NOT NULL DEFAULT false,
  view_score numeric(9,4),
  distance_score numeric(9,4),
  UNIQUE (configuration_id, section_id, row_label, seat_number)
);

CREATE INDEX seat_section_idx ON seat (section_id);
