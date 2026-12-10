# Video script — Ad Revenue Recovery (#1) — v3

Length about 6 min. All data synthetic. No client names. Sections 1–3: animated cards. Sections 4–7: screen recording with voice-over.

## 1. Introduction (title cards)
| On screen | Voice-over |
|---|---|
| "Communications, Media & Entertainment · Advertising sales" | This is a use case from the media and advertising side of our CME vertical. |
| "Ad Revenue Recovery" | It's called Ad Revenue Recovery. |
| "Booked → served → verified → billed → paid. Revenue slips where these disagree." | Every ad campaign moves through orders, delivery, third-party verification, invoices and payments. When those systems disagree, revenue quietly slips through the gaps. |

## 2. Why it matters (research flashes, 2 s each; figure big, source small underneath)
| Card | Source line |
|---|---|
| "US local advertising: $184.5B in 2026" | BIA, Apr 2026 |
| "US connected TV ad spend: $29.3B in 2026" | IAB, Jul 2026 |
| "Over half of digital media payments arrived late in 2025" | PYMNTS Intelligence and Edenred Pay, Oct 2025 |
| "30–40% of agency finance leaders' time goes on invoice reconciliation" | AvidXchange agency survey, May 2025 |
| "Top advertisers lose 19% of programmatic spend to media-quality issues" | ANA, May 2026 |

Voice-over across the flashes: The money is large and growing, and matching it is still slow, manual work for sellers, agencies and advertisers alike.

## 3. What EXL proposes (two-option card)
| On screen | Voice-over |
|---|---|
| "EXL Ad Revenue Recovery: a ledger, recovery rules, a review app and an AI explainer" | At EXL, we've built a recovery engine: one ledger across all the systems, rules that find the gaps, a review app, and an AI assistant that explains each case. |
| Option 1: "Open source or bring your own platform: the same design on open-source components in your cloud" | It can be delivered two ways. First, on open-source components, or on the data platform you already have. |
| Option 2: "Fully on Databricks: Unity Catalog, Lakeflow Jobs, Lakebase, Databricks Apps, Model Serving, AI/BI and Genie" | Second, hosted completely on Databricks. |
| "Today: the Databricks version" | Today I'll show you the Databricks version. |

## 4. The flow (simple diagram card)
| On screen | Voice-over |
|---|---|
| Booked → served → verified → billable → billed → paid | Every order line goes through six steps: booked, served, verified, billable, billed and paid. |
| Markers where two systems disagree | We compare them line by line, month by month, and every difference becomes a case with a dollar amount. |

## 5. Databricks pipeline (screen)
| On screen | Voice-over |
|---|---|
| Dashboard "quarter view": booked $37.6M → paid $36.0M | This is one quarter for a seller, across linear, streaming and digital: $37.6 million booked. |
| Jobs → uc1_pipeline (4 tasks), last run | One pipeline generates the quarter, reads the invoice PDFs, builds the revenue ledger with 11 recovery checks, and scores itself against known answers. |
| Unity Catalog lineage on gold_review_cases | Everything is governed in Unity Catalog, and lineage shows how each case is built from the source tables. |
| Score table, hard mode (eval_results or the numbers doc as a card) | On test data with 466 planted gaps and hundreds of look-alike cases that should not be flagged, it found all 466. |
| Holdout line (card) | Then we had look-alikes written blind, by someone who never saw the rules. It flagged none of 85 under the check they imitated. |
| Invoice PDF next to the billing line | It also reads invoice PDFs. Tables are read by code, not by the model, and every value is checked against the page. A PDF that fails a check goes to a person, never to a finding. |

## 6. App demo (screen, Revenue Review app)
| On screen | Voice-over |
|---|---|
| Queue: 422 cases, $341K recoverable | The review queue. 422 cases, worth $341 thousand recoverable, ranked by amount, age and confidence. |
| ORD-1134-01, L1, February and March | Here's an under-delivery case across two months. The facts are on one card, month by month. |
| Template explanation → click Rephrase | The explanation is written from the facts, at no model cost. If I want softer words, Rephrase uses the model, with every number checked. |
| ORD-1118-04, L13, PDF next to our records | Here the station's invoice shows a different rate from our billing system, line by line, with the text from the page. |
| Generate draft note → edit → save | A draft note to the agency, marked as a draft. I edit it, and the edit is saved as a new version. |
| Needs info / approve | A person decides every case. Nothing is sent from the app. |
| Genie: "Which advertisers have the most recoverable dollars this quarter, and which rule drives it?" | And leaders can simply ask in plain English. |
| Usage panel | The model only reads, explains and drafts. All money maths is SQL. A full diagnostic run costs a fraction of a cent. |

## 7. Ask (card)
| On screen | Voice-over |
|---|---|
| "Let's measure your recovery on one quarter of invoices: open source, your platform, or Databricks" | We'd start by measuring your actual recovery on one quarter of your invoices, on the platform that suits you. |
| EXL wordmark | Thank you. |

Wording rules: say "none of 85", never "0%". Don't claim lineage from raw files. If the queue numbers on screen differ from 422 / $341K on the day, use the on-screen numbers in the narration.
