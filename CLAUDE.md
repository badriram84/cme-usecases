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
- Each use case deploys from its own folder (`uc1/`, `uc5/`) as its own bundle; deploy only the one you are working on. Both sync `src/core` and `config/` as shared code. A change to `src/core` must pass both use cases' tests (`pytest -q` runs both) before it is deployed. Core smoke jobs exist in each bundle under a use-case prefix (`uc1_core_*`, `uc5_core_*`); job names never overlap.
- Small steps. `pytest` for local logic; a smoke job for Spark-only code.
- Windows + PowerShell.

## Commands
- Test: `pytest -q`
- Validate / deploy / run: from the use case's own folder (`cd uc1` or `cd uc5`):
  `databricks bundle validate|deploy -t dev --profile cme-free`, `databricks bundle run -t dev --profile cme-free <job>`

- The IDE Databricks bundle panel works only when uc1/ or uc5/ is opened as its own folder; the repo root has no databricks.yml.
- Truth comes from generator parameters, never from engine output; floors are set before a run.
- App deploy (UC1 Review): `powershell -File scripts/deploy_uc1_app.ps1` (shared helper `scripts/lib/deploy_app.ps1`: vendors src/, config/ and sql/uc1 into uc1/app, `bundle deploy`, then `databricks apps deploy cme-uc1-review`). Order the first time: deploy script, `uc1_lakebase_setup` (migrations, schema `uc1`), `uc1_app_grants`, open the app's Diagnostics page, `uc1_app_smoke`. The app reads cases from Delta and keeps only state, decisions and draft versions in Lakebase (no sync step). Template explanation is the default (zero tokens); Rephrase and Draft are on demand. No decorators (`@`) in `uc1/` files: a test forbids `@` there.
- Lakebase migrations for UC1: numbered files in `src/uc1_ad_revenue/db/migrations`, applied by `core/lakebase.py`; the app role gets INSERT-only on decisions/drafts/diagnostics and UPDATE only on `review_case_state` (`sql/uc1/app/*.sql`).

- App deploy (UC5 Studio): `powershell -File scripts/deploy_uc5_app.ps1` (vendors src/ and config/ into uc5/app, `bundle deploy`, then `databricks apps deploy cme-uc5-studio`). `uc5_app_smoke` runs as the deploying user: Free Edition refuses `run_as` the app's service principal (403, needs servicePrincipal.user); a Diagnostics page in the app is the open alternative.

- UC5 demo set (U5-D1): job `uc5_pipeline` chains the existing task files (single jobs stay for development); dashboard `uc5/dashboards/season_view.lvdash.json` deploys with the bundle (`uc5/resources/uc5_dashboard.yml`, catalog and schema from variables); `python scripts/create_uc5_genie.py` creates the Genie space once; run sheet in `docs/uc5_demo_script.md`. App text never shows an email (`ui.table`, `ui.who`), model waits are capped by `config/uc5/app.yaml`, edit calls have a 350-token output budget (`features:` in `config/llm.yaml`).

- UC1 demo set (U1-D1): job `uc1_pipeline` chains generate, doc_parse, build, score (single jobs stay for development); dashboard `uc1/dashboards/revenue_view.lvdash.json` deploys with the bundle (`uc1/resources/uc1_dashboard.yml`) and is published by `databricks lakeview publish <id> --warehouse-id <id> --embed-credentials`; `python scripts/create_uc1_genie.py` creates the Genie space once; run sheet `docs/uc1_demo_script.md`, numbers `docs/uc1_demo_numbers.md`. The uc1 target has no `mode: development` so job, dashboard and app names carry no "[dev username]" prefix. Deploy the demo data with `--var hard_mode=true --var holdout=v2`; `scripts/deploy_uc1_app.ps1` deploys with the variable defaults (false), so redeploy with those vars afterwards. `--var gen_seed=<n>` runs uc1_generate on another seed (0 = the seed in `config/uc1/gen.yaml`); holdout v2 scoring has a same-code and an any-code count (`holdout`, `holdout_any` suites).

## Layout
- `uc1/databricks.yml`, `uc1/resources/*.yml` (bundle cme_uc1_ad_revenue) and `uc5/databricks.yml`, `uc5/resources/*.yml` (bundle cme_uc5_venue_studio): bundles and jobs
- `src/<pkg>/jobs/*.py`: job entry points
- `config/dev.yaml`: workspace facts

## Data rules
- Money types: bronze may hold money as DOUBLE; silver and gold always cast money to `DECIMAL(18,2)` in SQL (amounts). Exceptions: unit rates are `DECIMAL(18,6)` and percentages `DECIMAL(9,6)`.
- Mapping step order (core/reader): rename, defaults, strip_money, value_maps, date_formats, casts, drop_extra. Integer columns with thousands separators go under `strip_money`.
- Findings: rules write findings only for amber, red or overpaid; green is never a finding. Overpaid is never recoverable (recoverable amount 0).
- Schema changes go in new numbered SQL files under `sql/uc1/ddl` (or `sql/uc5/ddl`) as ALTER statements; never drop tables that may hold data.
- DDL runner: each numbered file runs once and is recorded in `<schema>._ddl_applied` (name, checksum). Never edit an applied file (a changed checksum fails the setup job); add a new numbered file.

## Modularity (standing rule, both use cases)
- One concern per module. UC5: generator parts, demand model, pricing variants, guardrails, allotment, simulator and each scorer suite are separate modules.
- Pluggable parts go through a registry selected by config (UC5: `variant` in `config/uc5/pricing.yaml` -> `pricing/variants`), so a new one is a new module, not an engine edit.
- Each guardrail is its own module with its own fixture test, registered in a list (`pricing/guardrails/__init__.py`).
- The simulator is scorer-side (`scoring/simulator.py`); the pricing engine must not import it or the truth (test).
- Thresholds and gates live in config, not code. Shared code goes in `src/core` only when both use cases use it.
- A module over 400 lines gets a warning from the size test; refactor only what a step touches.

## Merge policy
- Merge into main locally when full `pytest -q` (all use cases) passes and no previously passing suite regresses.
- Never chain commit and merge in one command. Run the full `pytest -q`, confirm it passes, then merge.
- A pricing or quality gate is reported as met or missed. Missing it does not block the merge; it blocks "demo-ready".
- Gates are set before a run and are never changed after seeing a result.
