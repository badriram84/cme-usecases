-- UC5 operational store, part 7: what a person decided about each price recommendation shown in the Manifest Studio app.
-- The app never changes a price: this table only records approve / reject / note, who, when and why.

CREATE TABLE price_decisions (
  decision_id bigserial PRIMARY KEY,
  event_id text NOT NULL REFERENCES event (event_id),
  section text NOT NULL,
  days_out integer NOT NULL,
  decision text NOT NULL CHECK (decision IN ('approve', 'reject', 'note')),
  note text,
  recommended_face numeric(18,2),
  card_hash text,
  decided_by text NOT NULL,
  decided_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX price_decisions_event_idx ON price_decisions (event_id, section, days_out);
