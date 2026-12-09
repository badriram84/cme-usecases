# UC5 Venue Pricing Studio: demo run sheet (about 10 minutes)

All data is synthetic. Order follows the video script: dashboard, pipeline job, lineage, app, Genie, MLflow. Keep the app sidebar tier on **small**.
The app shows "Reviewer 1" for you; no email appears on any page.

## Before recording (warm-up, about 10 minutes)
1. Open the app URL once (Databricks, Compute, Apps, `cme-uc5-studio`). If the status is not RUNNING, start it and wait. Wait for the first page to load.
2. App, **Diagnostics**, **Run diagnostics**. Wait for "all steps passed" (smoke steps and the cannot-do probes). This warms the warehouse, Lakebase and the model endpoint.
3. App, **Pricing**, pick **EVT-2001**, days out **14**, choose the top section, click **Explain** once (fills the cache; the model can take a few seconds the first time).
4. App, **Manifest**, EVT-2001 and EVT-2002: pick **v1** in the version list and click **Roll back to the version selected above**. Each event then starts from a clean copy of v1, so the kill, hold and block requests below behave as written.
5. Open the dashboard once so its queries are cached. Open the Genie space and ask one throwaway question (first answer is slow, later ones are fast).
6. Close extra tabs. Browser zoom 110%.

## Steps
1. **Dashboard.** Open the published dashboard (it opens as "[dev ...] Venue Pricing Studio — season view"): https://dbc-e3dc4a5e-15bf.cloud.databricks.com/dashboardsv3/01f1f3a090d71b0b911b63b988e206ca/published Point at: sell-through vs pace for the next 30 days; the seat waterfall (pick another event in the Event filter); price change by level with reason codes; allotment action mix; forecast error by days out for both methods; LLM usage (calls, tokens, estimated cost).
2. **Pipeline job.** Workflows, **uc5_pipeline**, open the last successful run. Show the six tasks in order: Generate season data, Build seat manifests, Forecast sales, Recommend prices, Plan allotments, Score against truth. Show the run time per task. Last full run: 533 s (generation 236 s, build 74 s, forecast 54 s, prices 54 s, allotments 27 s, scoring 74 s). Do not start a new run on camera.
3. **Lineage.** Catalog, `workspace`, `cme_uc5`, table **gold_sales_pace**, tab **Lineage**, **See lineage graph**: silver_events, silver_seats and silver_ticketer_export feed it. Then open **gold_manifest_waterfall**, tab **Overview**: show the plain-English table comment, the column comments and the tags use_case, layer, data. Say plainly that waterfall, price, forecast and allotment tables are computed in Python from those tables and written back, so their graph shows the job, not the source tables.
4. **App: build a show.** Open the app. **Events**: five events, M1-M11 columns (EVT-2001 is "all clear"). Pick **EVT-2001**. **Manifest**: sellable, hold, kill, accessible and ops counts, seats by price level, section table, version timeline (the Rollback made in warm-up is the top row).
5. **Typed edit that applies.** **Edit**, type: **Kill section 101 row B seats 5 to 8, the camera goes there.**, **Preview**. Show the words behind each field, "4 seats change: sellable -> kill: 4" and "no new problems". Click **Apply (creates a new version)**: "Saved as vN (draft)". Then type: **Hold section 102 row B seats 5-8 for the sponsor until Friday.** and **Preview**: the release date is the computed Friday, 4 seats sellable -> hold. Do not apply this one.
6. **Typed edit that asks.** Type: **Hold section 105 row C seats 1-4 for the sponsor.** and **Preview**: a blue question asks for the release date; nothing is saved.
7. **Typed edit that is blocked.** In the sidebar pick **EVT-2002**. **Edit**, click **Example 6** (Release all sponsor holds and move section 103 row B seats 5-8 to price level 2.), **Preview**. Expect the red "Blocked by the manifest checks" with M8 (sellable seats would drift from the deal capacity). Nothing is saved.
8. **Price levels with reasons.** **Pricing**, EVT-2001, days out **14**. Show the per-level table (current face, recommended face, change %, reason codes), then the ranked sections with guardrail badges. Pick the top section, **Explain**: 3-5 plain sentences, every number from the table, ending with the approval line.
9. **Allotment board.** **Allotment**, days out **14**: decisions grouped by rescale, partner, hold, and the scheduled releases listed apart.
10. **Approve one.** Back on **Pricing**, type a note, click **Approve**: "Saved ... No price was changed", and the decision appears in the table below with "Reviewer 1".
11. **Genie.** Open the Genie space "Venue Pricing Studio" (https://dbc-e3dc4a5e-15bf.cloud.databricks.com/genie/rooms/01f1f3a1406c18bfa72d101052110131). Click the sample question **Which events next weekend have the biggest unsold risk and what is the recommended action?** Show the SQL it wrote and the table. Second question: **How many sections fall under each allotment action 14 days out?**
12. **MLflow forecast comparison.** Experiments, `cme_uc5_forecast_backtest` (https://dbc-e3dc4a5e-15bf.cloud.databricks.com/ml/experiments/3343892163267796). Select the runs for `comparables_pace_curve` and `ai_forecast`, **Compare**: error by days out (7, 14, 30) for both methods.

## If something is slow on camera
- A model call over 25 seconds shows a red or yellow notice in plain words and, for Explain, the template explanation. Press the button again; the second try is usually instant.
- If an event already has an edit applied from warm-up, the kill example may say the seats are not sellable: pick **v1** on Manifest and roll back, then repeat.
