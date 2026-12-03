-- UC1 review app, part 4: results of the Diagnostics page and the smoke job (core/app_diag.py). INSERT only.
CREATE TABLE app_diagnostics (
  diag_id bigserial PRIMARY KEY,
  run_id text NOT NULL,
  who text NOT NULL,
  step_no integer NOT NULL,
  step text NOT NULL,
  ok boolean NOT NULL,
  seconds numeric(8,2),
  info text,
  ts timestamptz NOT NULL DEFAULT now()
);
