-- UC5 operational store, part 4: allotment recommendations and the human decision on each one.

CREATE TABLE allotment_decision (
  decision_id bigserial PRIMARY KEY,
  event_id text NOT NULL REFERENCES event (event_id),
  section text NOT NULL,
  action text NOT NULL CHECK (action IN ('hold', 'rescale', 'release_holds', 'allot_partner')),
  qty integer NOT NULL CHECK (qty >= 0),
  floor_price numeric(18,2),
  by_date date,
  rationale text,
  approver text,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'rejected')),
  decided_at timestamptz,
  CHECK (status = 'proposed' OR (approver IS NOT NULL AND decided_at IS NOT NULL))
);

CREATE INDEX allotment_decision_event_idx ON allotment_decision (event_id, status);
