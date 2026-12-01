-- UC5 operational store, part 3: what each manifest version says about every seat, and its price levels.

CREATE TABLE manifest_seat (
  version_id bigint NOT NULL REFERENCES manifest_version (version_id),
  seat_id text NOT NULL REFERENCES seat (seat_id),
  status text NOT NULL CHECK (status IN ('sellable', 'kill', 'hold', 'ada', 'ops')),
  hold_party text CHECK (hold_party IN ('artist', 'promoter', 'sponsor', 'team', 'venue')),
  kill_reason text CHECK (kill_reason IN ('camera', 'stage', 'sound', 'sightline', 'other')),
  price_level integer,
  PRIMARY KEY (version_id, seat_id),
  CHECK (hold_party IS NULL OR status = 'hold'),
  CHECK (kill_reason IS NULL OR status = 'kill')
);

CREATE INDEX manifest_seat_status_idx ON manifest_seat (version_id, status);

CREATE TABLE price_level (
  version_id bigint NOT NULL REFERENCES manifest_version (version_id),
  level_no integer NOT NULL CHECK (level_no >= 1),
  face_price numeric(18,2) NOT NULL CHECK (face_price >= 0),
  all_in_price numeric(18,2) CHECK (all_in_price >= 0),
  max_price numeric(18,2) CHECK (max_price >= 0),
  seats_at_price integer NOT NULL DEFAULT 0 CHECK (seats_at_price >= 0),
  PRIMARY KEY (version_id, level_no)
);
