# OVERNIGHT LOG (branch overnight-02dec)

## Summary
All 4 tasks done on branch `overnight-02dec` (not pushed; main untouched). `pytest -q`: **97 passed, 1 skipped** (real-Postgres test, opt-in).

| Task | Commit | Databricks |
|---|---|---|
| 1 UC1 green constraint | b128cf8 | uc1_setup x2 OK; live `findings_band_ck` = amber/red/overpaid |
| 2 UC1 data generator | 7742b56 | uc1_setup x1 OK, uc1_generate (small) x1 OK |
| 3 UC5 templates/tables/setup | b7a614f | uc5_setup x1 OK; uc1_setup x1 re-run after a refactor OK |
| 4 UC5 Lakebase migrations | 3649415 | none (local only, no connection made) |

Databricks tables and row counts (uc1_generate --small, workspace.cme_uc1): silver_orders 60, silver_delivery_1p 15,612,
silver_verification_3p 3,903, silver_as_run 2,497, silver_invoices 150, silver_payments 50, silver_makegoods 6, truth_planted_gaps 50.
workspace.cme_uc5 (10 tables): 7 silver_* (empty), gold_price_recommendation and gold_allotment_recommendation (empty), gold_jurisdiction_rule (5 rows).
Gold tables in cme_uc1 are still empty (no detector yet).

### Decide in the morning
1. `delivery_1p` has 4 placement rows per line-day (template says one row per day per line) to reach ~165K rows. Alternative: 1 row/line-day (~39K rows) or more lines. Full scale lands at 155K (-6%).
2. Commission convention: billed = units x rate x (1 - commission%), i.e. net_rate is the pre-commission rate. Confirm.
3. `expected_gap_amt` is always positive money at stake; L4 and L6 are overbilling-type gaps and L12 is the whole unmatched line amount. Confirm this is what the detector scoring should compare against.
4. Overpaid rows are excluded from the 3-5% planted total (they add about 0.1%).
5. Linear lines use billing_basis `1p` (as-run count); there are no `grps`/`cpp` lines.
6. Job writes to the Volume root `/Volumes/workspace/cme_uc1/raw/` (folders standard/, client_x/, truth/, pdf/) as asked; silver tables are overwritten on every run (INSERT OVERWRITE).
7. I extended core: `core.messy` (`format_columns`, `value_maps_out`), `core.reader.to_spark_df`, and new `core/ddl.py` (uc1 setup now delegates to it). Say if you would rather keep core untouched.
8. UC5 jurisdictions: VT stored as a 10% markup cap; TX and FL used as the two no-cap examples; every row says "verify before use"; all_in_required is null. Please check the states and values.
9. UC5 types: seat_number/seat_from/seat_to are ints; x,y DECIMAL(18,4); expected_unsold_p50/p80 BIGINT; reason_codes a comma-separated string.
10. Migrations: need psycopg installed (not allowed tonight) before `python -m uc5_venue_studio.db.migrate` can run; set CME_TEST_PG=1 to enable the real-Postgres test.
11. Housekeeping: `.claude/` and `data/` are now in .gitignore (I first staged .claude/settings.local.json by mistake and removed it from the commit before moving on; it was never pushed).

## Task 1 - UC1 green constraint: DONE
- Added sql/uc1/ddl/50_findings_band_no_green.sql (DROP CONSTRAINT IF EXISTS + ADD CHECK band IN amber/red/overpaid, plus column comment ALTER). No table drops.
- 20_gold.sql band comment already read "amber | red | overpaid (green is never a finding)"; the live column comment is updated by the ALTER in file 50.
- Setup job now prints delta.constraints.* of gold_gap_findings. Tests: 64 passed.
- uc1_setup run 2x (both SUCCESS). Live: findings_band_ck = band IN ('amber', 'red', 'overpaid').
- Note: 30/40 re-add wider versions on each setup run, then 50 narrows again (file order); end state is correct.

## Task 2 - UC1 synthetic data generator: DONE
- Code: src/uc1_ad_revenue/gen/ (model.py, writer.py, pdfs.py, __main__.py), config/uc1/gen.yaml (seed 20270101, `--small` = 10%),
  mappings in src/uc1_ad_revenue/mappings/{standard,client_x}/<table>.yaml, client_x recipe in gen/recipes/client_x.yaml (copied to <root>/client_x/),
  job src/uc1_ad_revenue/jobs/generate.py + `uc1_generate` in resources/uc1_jobs.yml (deps pyyaml, faker, reportlab).
- Silver load is SQL (sql/uc1/load/10_load_silver.sql, INSERT OVERWRITE with CAST to the silver DECIMAL types; frames are staged as temp views).
  New DDL sql/uc1/ddl/60_truth.sql creates truth_planted_gaps (DECIMAL(18,2)). uc1_setup test updated (11 CREATEs).
- core changes: core.messy gained `format_columns` and `value_maps_out` (needed for realistic messy exports); core.reader gained `to_spark_df` (write_delta now uses it).
- Full-scale local result: 600 lines, delivery_1p 155,208 (target 165K, -6%), 3P 38,802 (1 row/line-day), as_run 25,047, invoices 1,490, payments 500, makegoods 80,
  billed $36.8M, planted gaps 3.96% of billings (+0.06% overpaid); truth has all 8 codes + overpaid.
- Tests: 75 passed (11 new for the generator).
- Databricks: uc1_setup 1 run SUCCESS (created truth_planted_gaps); uc1_generate (small) 1 run SUCCESS. Row counts:
  silver_orders 60, silver_delivery_1p 15,612, silver_verification_3p 3,903, silver_as_run 2,497, silver_invoices 150,
  silver_payments 50, silver_makegoods 6, truth_planted_gaps 50.
- Design choices to review: (a) 1P delivery has 4 placement rows per line-day (template says one per day) to reach ~165K rows; 3P is 1 row per line-day.
  (b) billed = units x rate x (1 - commission%); net_rate is treated as the rate before commission. (c) Linear lines use billing_basis 1p (as-run count).
  (d) expected_gap_amt is always positive money at stake (L4 and L6 are overbilling-type gaps, L12 is the unmatched line's amount).
  (e) Cancellation fees inside notice are billed as an extra invoice line for non-planted lines; planted L10 lines omit it.
  (f) Overpaid rows are excluded from the 3-5% planted total. (g) Job writes into the Volume root /Volumes/workspace/cme_uc1/raw/ (standard/, client_x/, truth/, pdf/).

## Task 3 - UC5 templates, Delta tables, setup job: DONE
- Templates (7 YAML + plain-English README.md) in src/uc5_venue_studio/templates/; DDL in sql/uc5/ddl (10_silver, 20_gold, 30_constraints: CHECK on allotment action);
  configs config/uc5/guardrails.yaml and jurisdictions.yaml (all rows "verify before use"); loader src/uc5_venue_studio/configs.py;
  job src/uc5_venue_studio/jobs/setup.py + `uc5_setup` in resources/uc5_jobs.yml; jurisdictions loaded by sql/uc5/load/10_load_jurisdictions.sql (cast to DECIMAL(9,6) in SQL).
- Refactor: DDL runner moved to core/ddl.py (run_ddl); uc1 setup now delegates to it. uc1_setup re-run after the refactor: SUCCESS, constraint still amber/red/overpaid.
- Tests: 90 passed (15 new for UC5).
- Databricks: uc5_setup 1 run SUCCESS. Tables in workspace.cme_uc5 (10): silver_seats, silver_ticketer_export, silver_kill_sheet, silver_holds,
  silver_resale_snapshots, silver_deal_sheet, silver_events, gold_price_recommendation, gold_allotment_recommendation, gold_jurisdiction_rule (5 rows loaded).
- Choices: seat_number / seat_from / seat_to / price_level / quantity are ints; x,y are DECIMAL(18,4); expected_unsold_p50/p80 are BIGINT seat counts;
  reason_codes is a comma-separated STRING. VT cap stored as markup cap 10% ("110 of original price"); two no-cap example states are TX and FL;
  all_in_required is null (unknown) in every example row.

## Task 4 - UC5 Lakebase migrations (local only): DONE
- src/uc5_venue_studio/db/migrations/001_venue_seats.sql (venue, configuration, section, seat), 002_event_manifest.sql (event, manifest, manifest_version),
  003_manifest_seats_prices.sql (manifest_seat, price_level), 004_allotment_decision.sql. Money NUMERIC(18,2), scores NUMERIC(9,4), CHECKs for all enumerated values.
- src/uc5_venue_studio/db/migrate.py: applies migrations in order using PG* env vars (psycopg or psycopg2, imported lazily; neither is installed here),
  records versions + checksums in schema_migrations, one transaction per migration. `--list` needs no connection. Nothing connected to anything.
- Tests: 97 passed, 1 skipped (the real-Postgres apply test only runs with CME_TEST_PG=1 and psycopg installed; other apply logic is tested with a fake connection).
- No Databricks commands for this task.
- Decisions: added surrogate keys (decision_id, manifest_id, section_id); manifest has one row per event; a decision that is approved/rejected must carry approver + decided_at.

# Session 2

## Task A - UC1 fixes: DONE
- placement_id: added to the delivery_1p template (after ad_server_line_id, required), `sql/uc1/ddl/70_add_placement_id.sql` (ALTER ADD COLUMN, nullable, last physical column),
  generator (4 placements per line-day, ids like AS-50001-P1; key (date, ad_server_line_id, placement_id) is unique), client_x recipe/mapping, load SQL (selects placement_id last to match the physical order).
  verification_3p is unchanged (still one row per line-day, no placement) - confirm.
- net_rate -> gross_rate: template, README, mappings, recipe, load SQL, generator; `sql/uc1/ddl/80_rename_net_rate_to_gross_rate.sql` enables Delta column mapping then RENAME COLUMN (+ comment). billed = units x gross_rate x (1 - commission%) with a test of the formula.
- core/ddl.py now also skips an ADD COLUMN whose column exists and a RENAME COLUMN whose old column is gone (so setup stays re-runnable). `ADD COLUMN IF NOT EXISTS` is a syntax error on this runtime, which is why the first uc1_setup run failed.
- Tests: 102 passed, 1 skipped.
- Databricks: uc1_setup 2 runs (1st failed on the IF NOT EXISTS syntax, 2nd SUCCESS); uc1_generate --small 2 runs (1st failed because placement_id was missing, 2nd SUCCESS).
  Row counts: silver_orders 60, silver_delivery_1p 15,612, silver_verification_3p 3,903, silver_as_run 2,497, silver_invoices 150, silver_payments 50, silver_makegoods 6, truth_planted_gaps 50.
  Not verified live: the "rename already done" skip on a re-run (covered by a fake-spark test only; run limit reached).
