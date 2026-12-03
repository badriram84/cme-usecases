-- UC1 review app, part 1: where each review case stands. case_id = case_key|rule_code. The only table the app may UPDATE.
-- Cases themselves stay in Delta; a row appears when someone first acts on a case.
CREATE TABLE review_case_state (
  case_id text PRIMARY KEY,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_review', 'approved', 'rejected', 'needs_info')),
  assignee text,
  updated_at timestamptz NOT NULL DEFAULT now()
);
