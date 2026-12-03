# UC5 Manifest Studio: demo script (about 10 minutes)

All data is synthetic. Open the app URL from the Databricks Apps page (`cme-uc5-studio`). Keep the sidebar tier on **small** unless a step says otherwise.
Examples are written for event **EVT-2001** and were checked against the live data. Edit accuracy is still being improved in U5-4b.4, so stay on these requests.

1. **Events.** Open *Events*. Expect a table of 5 events with date, configuration, latest version, and M1-M11 columns (EVT-2001 shows "all clear"). Pick **EVT-2001** in the sidebar.
2. **Manifest.** Open *Manifest*. Expect metrics for sellable / hold / kill / ada / ops, a bar chart of sellable seats by price level, a section table (rows, sellable, hold, kill), and a version timeline (newest first).
3. **Edit, clear request.** Open *Edit*, click **Example 1** ("Kill section 101 row C seats 5 to 8, the camera goes there."), click **Preview**.
   Expect "Kill seats" with section 101, row C, seats 5 to 8, reason camera marked *your words*, status confirmed marked *default*; "4 seats change: sellable -> kill: 4"; "no new problems" for M1-M11.
4. **Apply.** Click **Apply (creates a new version)**. Expect "Saved as vN (draft)". Go to *Manifest*: the timeline has a new top row; the older versions are untouched.
5. **Edit with a date.** Click **Example 2** ("Hold section 101 row D seats 5-8 for the sponsor until 2026-12-20."), **Preview**. Expect a hold with party sponsor, release date 2026-12-20 (*your words*), 4 seats `sellable -> hold`. Do not apply.
6. **Clarifying question.** Click **Example 3** ("Hold section 101 row C seats 1-4 for the sponsor."), **Preview**. Expect a blue question asking for the release date; nothing is previewed or saved.
7. **Price level move.** Click **Example 4** (move row E seats 5-8 to price level 3), **Preview**. Expect 4 seats changing price level. Click **Example 5** (section 999) and **Preview**: expect a question that section 999 is not in the seat layout.
8. **Rollback.** Back on *Manifest*, pick the version that was the latest before step 4, click **Roll back to the version selected above**. Expect a new version at the top of the timeline whose note says it is a copy of that version. Nothing is deleted.
9. **Pricing.** Open *Pricing*, choose **14** days out. Expect the per-level table, then a ranked section list (section 215, decrease, guardrail badge). Choose section 215, click **Explain**. Expect 3-5 plain sentences with every number matching the table, ending with the fixed approval line (a note says "fallback template used" if the model text failed its checks). Type a note, click **Approve**: expect "Saved ... No price was changed", and the decision appears in the table under the button. Switch to 30 or 7 days to show the list changes.
10. **Allotment and Usage.** Open *Allotment*: decisions grouped by rescale / partner / hold, and scheduled releases shown separately. Open *Usage*: this session's calls (tier, tokens in/out, latency, est DBU, est cost) and totals from `llm_calls`. In the sidebar switch the tier to **mid**, repeat step 9 on another section, and see the new call logged under tier `mid`.
