# UC1 demo numbers (fill the [brackets] in the video script)

All numbers: hard mode, full scale, seed 20270101, synthetic data. Run date 2026-12-09, schema `cme_uc1`, bundle `cme_uc1_ad_revenue` (dev).
Chain run once, in order: uc1_generate (job run 867072134193115) -> uc1_doc_parse (342438449172349, doc run id `docs-5a6139aa40`) -> uc1_build (159679783179177) -> uc1_score (958018754361975). Branch `u1-5-holdout-v2`, holdout set v2 on.

| Number | Value | Run id | Date |
|---|---|---|---|
| Planted gaps found (recall) | 466 of 466 = 100% | score 958018754361975 | 2026-12-09 |
| Precision on planted gaps | 100% (466 of 466 findings scored against truth) | score 958018754361975 | 2026-12-09 |
| Dollar recall | 99.95% ($1,625,221.54 found of $1,625,989.29 planted) | score 958018754361975 | 2026-12-09 |
| Known decoys wrongly flagged | 1 of 244 = 0.41% (gate: 10% max) | score 958018754361975 | 2026-12-09 |
| Holdout v2 wrongly flagged | 0 of 29 = 0% (gate: 15% max). Small sample: 95% upper bound is about 10% | score 958018754361975 | 2026-12-09 |
| PDF reading accuracy | 56 of 60 invoice PDFs read and passed all checks (93.3%); 4 went to the document review queue (3 printed-total mismatch, 1 header total missing); no document-error findings (gate met); 7 of 7 planted PDF-vs-billing gaps found | doc run `docs-5a6139aa40` | 2026-12-09 |
| Cases in review queue | 423 | build 159679783179177 | 2026-12-09 |
| Recoverable $ in queue | $341,215.57 | build 159679783179177 | 2026-12-09 |

Notes
- Planted $ found is $768 below planted: all of it in L2 ($171,132.14 planted, $170,360.45 found). Counts are exact. Cause not investigated.
- Recoverable $ is the sum of `total_recoverable_amt` over `gold_review_cases` (423 cases, 417 with recoverable above 0); overpaid is never recoverable. It is not the planted total.
- The holdout v2 sample has 29 decoys, not about 56: truth, noise and earlier decoys block most line-months (see the miss list in the session summary).
- Rules unchanged since U1-4a.6: Part 0 on main gave the same 466/466 and 1.0/1.0.
