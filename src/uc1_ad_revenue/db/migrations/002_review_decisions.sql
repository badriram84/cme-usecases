-- UC1 review app, part 2: what a person decided about a case. INSERT only (the app has no UPDATE or DELETE grant). Nothing is sent anywhere.
CREATE TABLE review_decisions (
  decision_id bigserial PRIMARY KEY,
  case_id text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('approve', 'reject', 'needs_info')),
  note text,
  user_name text NOT NULL,
  ts timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX review_decisions_case_idx ON review_decisions (case_id, ts);
