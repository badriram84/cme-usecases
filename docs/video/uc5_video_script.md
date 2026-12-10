# Video script — Venue Pricing Studio (#5) — v2.1

Length about 6 min. All data synthetic. No client names. Sections 1–3: animated cards. Sections 4–7: screen recording with voice-over.

## 1. Introduction (title cards)
| On screen | Voice-over |
|---|---|
| "Communications, Media & Entertainment · Sports & live entertainment" | This is a use case from the sports and live entertainment side of our CME vertical. |
| "Venue Pricing Studio" | It's called Venue Pricing Studio. |
| "Every show needs its own seat map, its own prices, and a plan for seats that won't sell on their own." | Before a single ticket is sold, every show needs its own seat map. Then the venue has to price each section well, and decide what to do with the seats that won't sell on their own. |

## 2. Why it matters (research flashes, 2 s each; figure big, source small underneath)
| Card | Source line |
|---|---|
| "About 170M tickets sold by late October, already above all of 2025" | Largest promoter-ticketer, Q3 2026 results, Nov 2026 |
| "Live music worldwide: above $41.5B by 2030" | PwC Global Entertainment & Media Outlook, Jun 2026 |
| "40% of event organisers used dynamic pricing in 2024; 54% open to it" | Eventex survey cited by Softjourn, Feb 2026 |
| "64% of UK adults call dynamic pricing unfair" | YouGov, 2024 |
| "New rules: accessible-seat parity, all-in prices, max-price disclosure" | US DOJ ADA guidance; US and EU pricing rules |

Voice-over across the flashes: Live events are bigger than ever, pricing is moving fast, and fans and regulators expect it to be fair and clear.

## 3. What EXL proposes (two-option card)
| On screen | Voice-over |
|---|---|
| "EXL Venue Pricing Studio: seat manifests, sales forecast, price bands and an allotment plan, with an AI assistant" | At EXL, we've built a studio that helps a venue build each show's seat map faster, price it with clear reasons, and plan what to do with unsold seats. |
| Option 1: "Open source or bring your own platform: the same design on open-source components in your cloud" | It can be delivered two ways. First, on open-source components, or on the data platform you already have. |
| Option 2: "Fully on Databricks: Unity Catalog, Lakeflow Jobs, Lakebase, Databricks Apps, MLflow, Model Serving, AI/BI and Genie" | Second, hosted completely on Databricks. |
| "Today: the Databricks version" | Today I'll show you the Databricks version. |

## 4. The flow (simple diagram card)
| On screen | Voice-over |
|---|---|
| Capacity → kills → accessible and ops seats → holds → sellable | Every show starts from the building's capacity. The production removes some seats, accessible seats are protected, partners hold blocks, and what's left is sellable. |
| Sellable → sales pace → price bands → allotment | Then: how fast is it selling, what should each section cost, and what do we do with seats that won't sell on their own. |

## 5. Databricks pipeline (screen)
| On screen | Voice-over |
|---|---|
| Dashboard "season view" | This is the season view: 300 events in one arena, sales against forecast, price changes by level, and the allotment plan. |
| Seat waterfall for EVT-2001: 18,000 → 13,724 sellable | For one show, the seat waterfall: 18,000 capacity down to 13,724 sellable. |
| Jobs → uc5_pipeline (6 tasks), last run | One pipeline runs it end to end: season data, seat manifests, sales forecast, price recommendations, allotment plan, and a score against known answers. It runs in about 9 minutes. |
| Unity Catalog lineage on gold_sales_pace | Every table is governed in Unity Catalog, with lineage back to the source tables. |
| Forecast error tile: 30 days out, built-in about 11% vs ours about 5.7% | We tested Databricks' built-in forecast against our own model based on similar past events. Close to the show they're about the same. A month out, when the pricing and allotment decisions are made, ours is about twice as accurate, so that's the one we use. |

## 6. App demo (screen, Manifest Studio app)
| On screen | Voice-over |
|---|---|
| Pick an event → seat waterfall | Here's one show: capacity, kills, holds, sellable, checked against the deal sheet. |
| Type "Hold section 105 row C seats 1–4 for the sponsor" → release-date question | I can type an edit in plain English. It asks when to release the hold, instead of guessing. |
| Type the Friday hold (102 row B) → applied as a new version, with a diff | Answered, and it lands as a new version with exactly which seats changed. |
| Type the EVT-2002 request → blocked, with the reason | If an edit would push the show outside the deal capacity, it's blocked with the reason. Nothing changes. |
| Price levels with reasons | Each price level gets a recommendation and a plain reason: pace, resale, weekday. Most move down a little, not up. |
| Allotment board → approve one | For seats that won't sell on their own, it suggests a price change first, then releasing holds, then partners, with a floor price and a date. Every decision is logged. |
| Genie: "Which price levels are recommended to go down the most, and why?" | And leaders can simply ask in plain English. |
| Usage tile: about 4,100 model calls, about $0.35 in total | The model only reads requests and writes explanations. All the maths is code. Over four thousand model calls in testing cost about thirty-five cents. |

## 7. Ask (card)
| On screen | Voice-over |
|---|---|
| "One-venue pilot · measured against a holdout · open source, your platform, or Databricks" | We'd start with one venue, measure the result against a holdout, on the platform that suits you. |
| EXL wordmark | Thank you. |

Wording rules: don't say "ours is better" without "a month out". Use only the known-good edit requests. If on-screen numbers differ on the day, use the on-screen numbers in the narration.
