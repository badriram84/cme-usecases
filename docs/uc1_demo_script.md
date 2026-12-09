# UC1 Ad Revenue Recovery: demo run sheet (about 10 minutes)

All data is synthetic (hard mode, holdout v2, main seed). Order follows the video script: dashboard, pipeline job, lineage, app queue, a two-month L1 case, an L13 PDF case, draft note and edit, decision, Genie. Numbers and run ids are in `docs/uc1_demo_numbers.md`.
The app shows "Reviewer 1" for you; no email appears on any page. Keep the app sidebar tier on **small**. Nothing is sent from the app.

## Before recording (warm-up, about 10 minutes)
1. Start the app: Databricks, Compute, Apps, `cme-uc1-review`. If the status is not RUNNING, start it and wait for RUNNING, then open https://cme-uc1-review-7474651729053242.aws.databricksapps.com once.
2. App, **Queue**: open it once and wait for the table (this warms the warehouse). The top line should read 422 cases and recoverable $341,190.02 (one of the cases changes by a few cents if the PDF reader is re-run, see the numbers file).
3. App, **Diagnostics**, **Run diagnostics**; wait for "all steps passed" (warms Lakebase and the model endpoint).
4. Pick the cases to show and open each once (the first open is slower):
   - `ORD-1134-01|L1` (Zorblax Media West): the two-month L1 case, February and March 2027, gap $13,011.93, recoverable $2,954.90.
   - `ORD-1118-04|L13` (Plumfield Broadcasting South): the PDF case, gap $8,817.16 for February 2027, file `STN-INV-202702-1118-01.pdf`.
   - On the L1 case, click **Rephrase** once so the model is warm.
5. Open the dashboard and the Genie space once; ask one throwaway question in Genie (the first answer is slow).
6. Close extra tabs. Browser zoom 110%.

## Steps
1. **Dashboard.** Open "Ad Revenue Recovery — quarter view": https://dbc-e3dc4a5e-15bf.cloud.databricks.com/dashboardsv3/01f1f3decb4f12ccb3e5477a7d0b8aee/published
   Left to right: booked $37.56M, served $37.21M, verified $27.38M, billable $36.79M, billed $36.03M, paid $35.99M (one quarter); recoverable dollars by rule code (L12 and L1 lead); top 10 advertisers; cases by age band and priority; PDF checks (all lines read by code, 4 PDFs queued with reasons); LLM usage and estimated cost (about $0.24 in total over 2,110 calls).
2. **Pipeline job.** Jobs, `uc1_pipeline`: https://dbc-e3dc4a5e-15bf.cloud.databricks.com/jobs/280470929033201 . Four tasks with readable names: Generate quarter data, Read invoice PDFs, Build revenue ledger and rules, Score against truth. Open the last run (about 14 minutes in total, the PDF task is the long one).
3. **Lineage.** Catalog, `workspace.cme_uc1`, table `gold_review_cases`, Lineage. Show silver tables, then `gold_gap_findings`, then `gold_findings_priority`, then `gold_review_cases`; also `gold_revenue_ledger`. Say what lineage does not show: the raw files and PDFs in the Volume (no table upstream of silver) and the score table (written from Python).
4. **App queue.** Open the app, *Queue*. Cases, recoverable $ and gap $ are at the top; overpaid cases count 0 recoverable. Sidebar: *Rule code* = `L1`, add *Age* = `91+ days`; the total follows. Clear the filters.
5. **Two-month L1 case.** *Case*, pick `ORD-1134-01|L1`. Show the per-month table (February and March 2027: booked, delivered, billed, billable, gap), then the template explanation (the caption says no LLM, no tokens). Click **Rephrase**: the reworded text appears with "checks passed" and the seconds taken. If the endpoint hangs, the app waits, retries once and keeps the template.
6. **L13 PDF case.** *Case*, pick `ORD-1118-04|L13`. Show the PDF side next to our records side by side: the rate printed on the PDF line against the billing rate, the source text copied from the page, clause C-DOC-01. Say: the PDF was read by code and checked; a PDF that fails a check goes to a person, never to a finding (4 PDFs queued: 3 printed-total errors planted, 1 header the reader could not complete).
7. **Draft note and edit.** Click **Generate draft note (mid tier)**. The draft has a red dashed border and ends with "DRAFT for internal review. Not sent." Change a sentence in the *Edit* box, click **Save as new version**; *All versions* shows version 1 (model) next to version 2 (edited).
8. **Decision.** Type a note ("agency to confirm line"), click **Needs info**. The status line changes; the decision appears in the history table (insert-only).
9. **Usage and ledger (short).** *Ledger summary*: booked to paid, recoverable by rule code and by advertiser. *Usage*: this session's calls and the totals.
10. **Genie.** Open the "Ad Revenue Recovery" space: https://dbc-e3dc4a5e-15bf.cloud.databricks.com/genie/rooms/01f1f3e169741cde8e3dbd0e2d793e55
    Ask: "Which advertisers have the most recoverable dollars this quarter, and which rule drives it?" Other sample questions: cases and recoverable total by rule code; ORD-1103-04 by month from booked to paid; findings older than 90 days with recoverable above 1,000; underpaid and overpaid totals.

## If something goes wrong
- App not RUNNING: start it from Compute, Apps and wait for RUNNING.
- Rephrase or Draft is slow: wait (25 s cap, one retry); the template stays.
- The counts differ by one case after a re-run of `uc1_pipeline`: the PDF reader (`ai_parse_document`) is not deterministic; see the numbers file.
