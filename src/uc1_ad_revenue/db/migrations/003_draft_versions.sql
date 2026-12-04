-- UC1 review app, part 3: draft note versions. INSERT only: an edit is a new version, never an overwrite. Version 1 is the model's draft.
CREATE TABLE draft_versions (
  case_id text NOT NULL,
  version integer NOT NULL,
  text text NOT NULL,
  source text NOT NULL CHECK (source IN ('model', 'edited')),
  user_name text NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (case_id, version)
);
