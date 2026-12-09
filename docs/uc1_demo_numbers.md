# UC1 demo numbers (fill the [brackets] in the video script)

All numbers: hard mode, full scale, holdout set v2, synthetic data, schema `cme_uc1`, bundle `cme_uc1_ad_revenue` (dev). Run date 2026-12-09.
Rules at the time of Part 1: unchanged since U1-4a.6 (no rule edit between these runs). Branch `u1-d1-demo-prep`.

## 1. Blind holdout v2: wrongly flagged decoys (before any rule change)

Holdout v2 decoys are legitimate look-alikes written blind and scored once per seed. Two ways to count a decoy as wrongly flagged:
- **same-code**: a finding with the code the decoy looks like (the gate).
- **any-code**: any finding, including L13, on the decoy's line-month.

| Seed | Decoys | Wrongly flagged, same-code | Wrongly flagged, any-code | Job run ids (generate / doc_parse / build / score) | Date |
|---|---|---|---|---|---|
| 20270101 (main) | 29 | 0 (0%) | 1 (3.4%): `H2_reference_corrected_rebill-002`, L13 (a planted PDF rate gap on the same line-month, see section 4) | 427308081658583 / 382732111328914 / 675931123411182 / 347323997472666 (doc run `docs-7adfba46fd`) | 2026-12-09 |
| 20270202 | 29 | 0 (0%) | 0 (0%) | 1013208276402022 / 931902857042279 / 1089230844954776 / 611484033153043 | 2026-12-09 |
| 20270303 | 27 | 0 (0%) | 0 (0%) | 577197954087321 / 804690316263382 / 857414930155907 / 328778829948672 (doc run `docs-fac0068da0`) | 2026-12-09 |
| **Pooled, 3 seeds** | **85** | **0 of 85 = 0%** (95% upper bound 3.5%) | **1 of 85 = 1.2%** (95% upper bound 5.5%) | | |

Per kind, pooled over the 3 seeds (same-code and any-code are both 0, except the rebill kind under any-code):
agency_rate_cut 8, added_value_schedule 5, commission_uplift 8, credit_memo_short_pay 15, currency_switch 5, open_makegood 14, reference_corrected_rebill 16 (any-code 1), split_invoice_lines 14. Gate: 15% max (met on every seed). The main-seed figure (29 decoys) is the one first scored in U1-5; the re-run reproduces it, so the rules and data are the same.
The one any-code hit is not a false alarm: `ORD-1033-01` Feb 2027 also carries a *planted* PDF rate gap (PDF CPM $7.93 vs billing $7.53, $435.93, file `DIG-INV-202702-1033-37.pdf`). The generator planted a rebill decoy and a PDF rate gap on the same line-month; the finding is correct. Without that collision the any-code count is 0 of 85. I did not change the count or the gate.

Seed 20270202 missed the L13 gate (6 of 7 planted PDF-vs-billing gaps found; the overall recall was 447 of 449, 99.6%). That is a result, reported as missed; it is not a holdout figure and I did not change anything after seeing it.
That run's score task showed three attempts in the job output (same data, same numbers); the numbers above are identical in each.

## 2. Main seed, before the L13 fix (rules as in U1-5)

| Number | Value | Run id |
|---|---|---|
| Planted gaps found (recall) | 466 of 466 = 100% | score 347323997472666 |
| Precision on planted gaps | 100% (466 of 466 findings scored against truth) | score 347323997472666 |
| Dollar recall | 99.95% ($1,625,221.54 found of $1,625,989.29 planted) | score 347323997472666 |
| Known decoys wrongly flagged | 1 of 244 = 0.41% (gate 10% max) | score 347323997472666 |
| PDF-vs-billing (L13) planted gaps found | 7 of 7, plus 1 extra finding (precision 7 of 8): ORD-1114-03 Feb 2027, $255.49, a PDF misread, see section 3 | score 347323997472666 |

## 3. PDF numbers (60 invoice PDFs, doc run `docs-7adfba46fd`)

Stated as four numbers, not one accuracy:

| Measure | Value |
|---|---|
| Header accuracy (invoice id, order ref, period start and end, total) on the 56 PDFs that were read | 56 of 56 = 100% (all 5 fields on every one) |
| Line accuracy on those 56 PDFs | 4,703 of 4,704 lines exactly right = 99.98%. The one miss: `STN-INV-202702-1114-11.pdf` line 107 read spot id AD-564 for AD-563 (rate, units and amount were right, so no dollar effect) |
| Planted document errors found | 3 of 3 (the three printed-total mismatches went to the review queue, none became a finding) |
| Good PDFs wrongly queued | 1 of 57 good PDFs: `STN-INV-202702-1113-16.pdf`, reason "header total missing" |

So 4 PDFs were queued, not 3: the 3 planted errors plus one good PDF. Why the 4th: the header read (a model call) came back with no total on every attempt, so the file failed the header check. The page does print "Total due: $84,475.45" at the bottom of the last page (checked by reading the PDF text with the same code), so this is a model read miss, not bad data, and not a rule decision. It is a safe failure: the PDF goes to a person and produces no finding.

The one wrong line is the source of the one extra L13 finding: `ai_parse_document` read spot id AD-564 where the PDF prints AD-563 (line 107, 21 Feb 2027 11:57:06). The table code trusted it, no check can catch a wrong id, and L13 then saw a spot with no as-run row: finding `L13-ORD-1114-03-202702`, $255.49, not planted (the planted L13 total is $20,576.88 found of $21,715.06; precision 7 of 8). "56 of 60 read" counted the 3 planted errors as failures to read, which they are not; they are correct catches.

## 4. After the L13 fix (the blind figures above stay the honest ones)

L13 now nets the billing side: a credit memo row cancels the billed row it reverses (same invoice, rate, units, amount and month), so a reversed original is dropped and its re-bill is what the PDF is compared with. It is generic (no decoy ids). Run: `uc1_pipeline` run 767890494140072 (generate, read PDFs, build, score), 2026-12-09, main seed, holdout v2.

| Number | Before the fix (score 347323997472666) | After the fix (pipeline 767890494140072) |
|---|---|---|
| Planted gaps found | 466 of 466, recall 1.0, precision 1.0 | 466 of 466, recall 1.0, precision 1.0 (unchanged) |
| Dollar recall | 99.95% ($1,625,221.54 of $1,625,989.29) | same |
| L13 planted gaps found | 7 of 7, 8 findings (precision 7 of 8) | 7 of 7, 7 findings (precision 7 of 7) |
| Known decoys wrongly flagged | 1 of 244 | 1 of 244 |
| Holdout v2 wrongly flagged, same-code | 0 of 29 | 0 of 29 |
| Holdout v2 wrongly flagged, any-code | 1 of 29 (rebill, L13) | 1 of 29 (rebill, L13) |
| Cases in review queue | 423 | 422 (after the build re-run: the same) |
| Recoverable $ in queue | $341,215.57 | $341,190.02 |

What the fix did and did not change, said plainly:
- The netting changed no finding in this data. The rebill decoy `H2_reference_corrected_rebill-002` (ORD-1033-01, February 2027) still carries an L13 finding, and it should: the PDF prints CPM $7.93, billing says $7.53 after the credit and re-bill, a planted PDF rate gap of $435.93 (found $435.93). So I could not show "the rebill decoy no longer flagged" and did not suppress it. The any-code hit is a generator collision, not a false alarm.
- The queue went from 423 cases to 422 and $25.55 less recoverable between the two runs for a different reason: in the earlier run the PDF reader misread one spot id (section 3) and L13 raised the $255.49 spots finding. The new run read that PDF correctly. The reader (`ai_parse_document`) is not deterministic from run to run. The same good PDF (`STN-INV-202702-1113-16.pdf`, header total missing) was queued in both runs.
- L2 dollars: found $170,360.45 against $171,132.14 planted, $771.69 lower on matched pairs (two March 2027 findings: ORD-1078-03 by $517.94 and ORD-1090-02 by $253.75). Cause: L2 is judged over the flight to date, and in February each line was over-billed by exactly that amount (an L4 finding: invoice used the first-party count where the order bills on third-party). The cumulative billed-to-date is higher by that amount, so the March over-delivery gap is smaller by it. That is a definition choice (cumulative netting, written to stop month-end noise from creating false findings), not a bug. I did not change it. The overall $ shortfall is $768 because L4 and L11 are a few dollars above planted.
- L13 rate dollars use the commission-net rate difference; two planted rate gaps are lower in found $ than planted for that reason (ORD-1059-03 $8,366.45 against $9,296.05; ORD-1118-04 $8,817.16 against $9,281.22). Counts are exact.

## 5. Other numbers

| Number | Value | Run id |
|---|---|---|
| Review queue now | 422 cases, 416 with recoverable above 0 | build run after the pipeline |
| Recoverable $ in queue | $341,190.02 | same |
| Pipeline times | Generate quarter data 104 s, Read invoice PDFs 513 s, Build revenue ledger and rules 159 s, Score against truth 32 s; total 809 s | pipeline 767890494140072 |
| LLM usage, all runs on this schema | 2,110 calls, est. cost about $0.24 | `llm_calls` |

Notes
- Recoverable $ is the sum of `total_recoverable_amt` over `gold_review_cases`; overpaid is never recoverable. It is not the planted total.
- The holdout v2 sample has 27 to 29 decoys per seed because truth, noise and earlier decoys block most line-months.
