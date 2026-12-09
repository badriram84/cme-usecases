# UC1 demo numbers (fill the [brackets] in the video script)

All numbers: hard mode, full scale, holdout set v2, synthetic data, schema `cme_uc1`, bundle `cme_uc1_ad_revenue` (dev). Run date 2026-12-09.
Rules at the time of Part 1: unchanged since U1-4a.6 (no rule edit between these runs). Branch `u1-d1-demo-prep`.

## 1. Blind holdout v2: wrongly flagged decoys (before any rule change)

Holdout v2 decoys are legitimate look-alikes written blind and scored once per seed. Two ways to count a decoy as wrongly flagged:
- **same-code**: a finding with the code the decoy looks like (the gate).
- **any-code**: any finding, including L13, on the decoy's line-month.

| Seed | Decoys | Wrongly flagged, same-code | Wrongly flagged, any-code | Job run ids (generate / doc_parse / build / score) | Date |
|---|---|---|---|---|---|
| 20270101 (main) | 29 | 0 (0%) | 1 (3.4%): `H2_reference_corrected_rebill-002`, L13 | 427308081658583 / 382732111328914 / 675931123411182 / 347323997472666 (doc run `docs-7adfba46fd`) | 2026-12-09 |
| 20270202 | 29 | 0 (0%) | 0 (0%) | 1013208276402022 / 931902857042279 / 1089230844954776 / 611484033153043 | 2026-12-09 |
| 20270303 | 27 | 0 (0%) | 0 (0%) | 577197954087321 / 804690316263382 / 857414930155907 / 328778829948672 (doc run `docs-fac0068da0`) | 2026-12-09 |
| **Pooled, 3 seeds** | **85** | **0 of 85 = 0%** (95% upper bound 3.5%) | **1 of 85 = 1.2%** (95% upper bound 5.5%) | | |

Per kind, pooled over the 3 seeds (same-code and any-code are both 0, except the rebill kind under any-code):
agency_rate_cut 8, added_value_schedule 5, commission_uplift 8, credit_memo_short_pay 15, currency_switch 5, open_makegood 14, reference_corrected_rebill 16 (any-code 1), split_invoice_lines 14. Gate: 15% max (met on every seed). The main-seed figure (29 decoys) is the one first scored in U1-5; the re-run reproduces it, so the rules and data are the same.

Seed 20270202 missed the L13 gate (6 of 7 planted PDF-vs-billing gaps found; the overall recall was 447 of 449, 99.6%). That is a result, reported as missed; it is not a holdout figure and I did not change anything after seeing it.
That run's score task showed three attempts in the job output (same data, same numbers); the numbers above are identical in each.

## 2. Main seed, before the L13 fix (rules as in U1-5)

| Number | Value | Run id |
|---|---|---|
| Planted gaps found (recall) | 466 of 466 = 100% | score 347323997472666 |
| Precision on planted gaps | 100% (466 of 466 findings scored against truth) | score 347323997472666 |
| Dollar recall | 99.95% ($1,625,221.54 found of $1,625,989.29 planted) | score 347323997472666 |
| Known decoys wrongly flagged | 1 of 244 = 0.41% (gate 10% max) | score 347323997472666 |
| PDF-vs-billing (L13) planted gaps found | 7 of 7, plus 1 extra finding (the rebill decoy, see above) | score 347323997472666 |

## 3. PDF numbers (60 invoice PDFs, doc run `docs-7adfba46fd`)

Stated as four numbers, not one accuracy:

| Measure | Value |
|---|---|
| Header accuracy (invoice id, order ref, period start and end, total) on the 56 PDFs that were read | 56 of 56 = 100% (all 5 fields on every one) |
| Line accuracy on those 56 PDFs | 4,703 of 4,704 lines exactly right = 99.98%. The one miss: `STN-INV-202702-1114-11.pdf` line 107 read spot id AD-564 for AD-563 (rate, units and amount were right, so no dollar effect) |
| Planted document errors found | 3 of 3 (the three printed-total mismatches went to the review queue, none became a finding) |
| Good PDFs wrongly queued | 1 of 57 good PDFs: `STN-INV-202702-1113-16.pdf`, reason "header total missing" |

So 4 PDFs were queued, not 3: the 3 planted errors plus one good PDF. Why the 4th: the header read (a model call) came back with no total on every attempt, so the file failed the header check. The page does print "Total due: $84,475.45" at the bottom of the last page (checked by reading the PDF text with the same code), so this is a model read miss, not bad data, and not a rule decision. It is a safe failure: the PDF goes to a person and produces no finding. "56 of 60 read" counted the 3 planted errors as failures to read, which they are not; they are correct catches.

## 4. Other numbers

| Number | Value | Run id |
|---|---|---|
| Cases in review queue | 423 | build 675931123411182 |
| Recoverable $ in queue | $341,215.57 | build 675931123411182 |

Notes
- Recoverable $ is the sum of `total_recoverable_amt` over `gold_review_cases` (423 cases, 417 with recoverable above 0); overpaid is never recoverable. It is not the planted total.
- Planted $ found is $768 below planted: all of it in L2 ($171,132.14 planted, $170,360.45 found). Counts are exact.
- The holdout v2 sample has 29 decoys per seed because truth, noise and earlier decoys block most line-months.
