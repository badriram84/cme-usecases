# CME use cases

Two use cases on Databricks sharing one core library:
- **uc1_ad_revenue**: seller-side ad revenue ledger.
- **uc5_venue_studio**: venue manifest + pricing studio.
- Shared code lives in `src/core`.

## Rules
- All money and pricing maths in SQL or plain Python. LLMs only classify, explain,
  draft, or turn typed commands into validated JSON. Every LLM number is checked
  against the data.
- SQL lives in `.sql` files (Databricks SQL) under `sql/uc1` and `sql/uc5`.
- Read catalog/schema/volume/endpoint values from `config/dev.yaml` or bundle
  variables. Never hard-code them.
- Synthetic data only. No real company or person names.
- Serverless only (Databricks Free Edition): no clusters, no Scala/R. Respect limits:
  one active pipeline per type, max 3 apps, 5 concurrent job tasks, daily compute quota.
- No wheel build. Jobs run plain Python files via `spark_python_task`; pip deps go in
  the job `environments` block.

## Workflow
- Small steps. `pytest` for local logic; a smoke job for Spark-only code.
- Windows + PowerShell.

## Commands
- Test: `pytest -q`
- Validate: `databricks bundle validate -t dev --profile cme-free`
- Deploy: `databricks bundle deploy -t dev --profile cme-free`
- Run: `databricks bundle run -t dev --profile cme-free <job>`

## Layout
- `databricks.yml`, `resources/*.yml`: bundle and jobs
- `src/<pkg>/jobs/*.py`: job entry points
- `config/dev.yaml`: workspace facts

## Data rules
- Money types: bronze may hold money as DOUBLE; silver and gold always cast money to `DECIMAL(18,2)` in SQL (amounts). Exceptions: unit rates are `DECIMAL(18,6)` and percentages `DECIMAL(9,6)`.
- Mapping step order (core/reader): rename, defaults, strip_money, value_maps, date_formats, casts, drop_extra. Integer columns with thousands separators go under `strip_money`.
- Findings: rules write findings only for amber, red or overpaid; green is never a finding. Overpaid is never recoverable (recoverable amount 0).
- Schema changes go in new numbered SQL files under `sql/uc1/ddl` (or `sql/uc5/ddl`) as ALTER statements; never drop tables that may hold data.
- DDL runner: each numbered file runs once and is recorded in `<schema>._ddl_applied` (name, checksum). Never edit an applied file (a changed checksum fails the setup job); add a new numbered file.
