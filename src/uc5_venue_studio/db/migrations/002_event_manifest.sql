-- UC5 operational store, part 2: events, and the manifest (one per event) with its versions.
-- A version is a full snapshot of seat statuses; a published version is never edited.

CREATE TABLE event (
  event_id text PRIMARY KEY,
  venue_id text NOT NULL REFERENCES venue (venue_id),
  configuration_id text NOT NULL REFERENCES configuration (configuration_id),
  category text NOT NULL CHECK (category IN ('concert', 'basketball', 'hockey', 'family')),
  event_date date NOT NULL,
  on_sale_date date,
  state char(2),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX event_venue_idx ON event (venue_id);

CREATE TABLE manifest (
  manifest_id bigserial PRIMARY KEY,
  event_id text NOT NULL UNIQUE REFERENCES event (event_id),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE manifest_version (
  version_id bigserial PRIMARY KEY,
  manifest_id bigint NOT NULL REFERENCES manifest (manifest_id),
  version_no integer NOT NULL CHECK (version_no >= 1),
  parent_version_id bigint REFERENCES manifest_version (version_id),
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
  created_by text NOT NULL,
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (manifest_id, version_no)
);

CREATE INDEX manifest_version_parent_idx ON manifest_version (parent_version_id);
