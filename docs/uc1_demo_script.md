# UC1 Revenue Review: demo script (9 steps, about 8 minutes)

App: `cme-uc1-review` (Databricks Apps). All data is synthetic. Cases below are from the hard FULL dataset (405 open cases); the queue is sorted by
priority, so the ranks quoted are for that dataset. Nothing is sent from the app.

1. **Queue.** Open the app. It lands on *Queue*. Point at the three numbers at the top: cases shown, recoverable $ (about $313,170 over 405 cases) and gap $.
   Overpaid cases count 0 recoverable.
2. **Filter.** Sidebar: *Rule code* = `L1`, then add *Age* = `91+ days`. The recoverable total at the top follows the filter. Clear both filters.
3. **L12 with the caveat (rank 1).** Click the first row (`ORD-1103-04|L12`, Acme Imaginary Brands North), then **Open selected case**.
   The explanation is the template (the caption says "no LLM, no tokens"). Read the last sentence before the next step: *"Matched by elimination. Please confirm the order reference."* — added by code, not the model.
4. **Rephrase.** Click **Rephrase** (sidebar tier = small). A reworded explanation appears with "checks passed" and the seconds taken. If the endpoint hangs, the app waits 25 s, retries once, then keeps the template and says so.
5. **Draft note.** Click **Generate draft note (mid tier)**. The draft shows with a red dashed border and a DRAFT watermark and ends with "DRAFT for internal review. Not sent."
   Change a sentence in the *Edit* box and click **Save as new version**; open *All versions* to show version 1 (model) is still there next to version 2 (edited).
6. **Decision.** Type a note ("agency to confirm line"), click **Needs info**. The status line under the title changes; the decision appears in the table at the bottom (insert-only history).
7. **L1 multi-month case.** In *Case*, pick `ORD-1134-01|L1` (Zorblax Media West, rank 30; or filter Queue by `L1`). Show the **Per-month facts** table
   (February 2027 and March 2027: booked, delivered, billed, billable, gap) and the explanation that says "in 2 months ... total $13,011.93 ... the per-month table on the card gives the figures".
8. **L3 and a payment case.** Pick `ORD-1003-01|L3` (Gadzooks Gizmo Group North, rank 15: ad server 2,103,011 vs verification 1,629,008, 22.5% apart, $8,831.62).
   Then `ORD-1012-02|underpaid` (Quibble Quarry Advertising West, rank 101: invoice billed $174,564.67, cash applied $167,478.94, difference $7,085.73) and show its evidence row (the payment) and clause C-PAY-01.
9. **Ledger summary, Usage, Diagnostics.** *Ledger summary*: booked → served → verified → billable → billed → paid, then recoverable $ by rule code and by advertiser.
   *Usage*: this session's calls (tier, tokens, latency, est_dbu, est_cost) and the totals from `llm_calls`. *Diagnostics*: click **Run diagnostics**; 9 steps run as the app's own identity and are written to `app_diagnostics`.
