# M5 — Marketplace expansion (Phase 5)

**Goal:** a second market (UAE) goes live by configuration, not a fork (BO‑4). Later tracks add monetisation, partner services, advanced AI and scale. Sources: [PRODUCT_ROADMAP Phase 5](../../product/ai-real-estate-agent/PRODUCT_ROADMAP.md#phase-5--marketplace-expansion-ongoing-quarterly-increments), [MVP_SCOPE §1 (UAE staging readiness), §7 checklist](../../product/ai-real-estate-agent/MVP_SCOPE.md), [PRD_MASTER](../../product/ai-real-estate-agent/PRD_MASTER.md) FR‑AI‑009 (AE: English, Arabic), FR‑LST‑004, E6 (agent licensing such as RERA/BRN, cheque rents).

**Started:** 2026‑11‑30 (session 43, owner decision "start M5 planning"). M0–M4 and M6 are code complete apart from owner-gated and release-gated work.

**Exit signal (M5 "Second market live"):** the MVP_SCOPE §7 launch readiness checklist passes for AE. Development can reach "AE ready in staging"; going live needs the owner items below.

## What exists for AE already (audit, session 43)
| Area | State |
|---|---|
| Market row | `AE`, status `beta`, AED, languages `['en']` (Arabic not yet enabled) |
| Market pack | `apps/markets/ae/`: cities, document types (Emirates ID, Title Deed, Oqood), financing calculator (DLD 4 %), knowledge |
| Listing schema | `rera_permit_number` (RERA/Trakheesi), `broker_orn`, `freehold`, `chiller_free`, `rent_cheques` (migration 0004 of `markets`) |
| Locations | 11 AE places seeded |
| Language | `apps.ai.lang.detect` recognises Arabic (`ar`); guardrail refusals, errors and the kill-switch reply have Arabic; the org/market language directive exists in `ai/context.py`; no Arabic eval cases (added in T‑5013a) |
| Agent licence | `Agent.license_number` (free text; no market-specific format, no expiry, not checked) |
| Data residency | AE orgs may use a regional DB alias; org knowledge refuses regional orgs (KI‑138) |

## Tracks and tasks
| ID | P | Track | Deliverable | Depends on |
|---|---|---|---|---|
| T‑5011 ✅ | P1 | UAE / Arabic | Arabic-script folding in listing search: harakat, tatweel, alef/yaa/kaf/ta-marbuta/hamza variants and Arabic-Indic digits fold the same way in the stored document (DB function in the search trigger) and in the query | — |
| T‑5012 ✅ | P1 | UAE / Arabic | Arabic place matching: fold Arabic in `locations.normalise`, re-derive `match_key` for existing rows, Arabic aliases for the seeded AE places (Dubai Marina, JVC, Downtown …) | T‑5011 |
| T‑5013a ✅ | P1 | UAE / Arabic | Arabic safeguards: guardrails, fairness policy, untrusted listing text and grounding read folded Arabic; 43 Arabic cases in the offline eval suites, required by the gate (KI‑143) | T‑5011 |
| T‑5013b | P1 | UAE / Arabic | Arabic conversations: AE market `languages = ['en', 'ar']`; Arabic fixed replies reviewed; Arabic extraction cases in the live eval gate | owner: Arabic copy review; paid eval runs |
| T‑5014 | P1 | UAE / licensing | Licence fields: agent BRN and org ORN per market with format checks and expiry; AE listings need a permit number before publishing (feature-flagged per market); shown on public listing pages | owner + legal: which numbers are mandatory |
| T‑5015 ✅ | P2 | UAE / rentals | AE rental conventions in search and the assistant: yearly rent with cheque count, deposit, chiller/DEWA notes; price-context labels per market | T‑5013 |
| T‑5016 | P2 | UAE / readiness | AE staging readiness: seed data, a staging org, end-to-end checks of the MVP flows in Arabic and English, `check_release` market checks; the §7 checklist per market | T‑5012…T‑5015 |
| T‑5020 | P2 | Monetisation | Featured listings (always labelled "Featured"; never changes the order of the AI agent's own ranking without the label) | owner: pricing, payment provider |
| T‑5021 | P3 | Monetisation | Usage-based AI add-ons and developer packages on the plan limits (T‑3080) | owner: pricing; T‑3080 |
| T‑5022 | P3 | Monetisation | API access for partners: keys, quotas, terms | owner: terms |
| T‑5030 | P3 | Partners | Mortgage, insurance and movers referral directory with disclosures | owner: partners, disclosure copy |
| T‑5040 | P3 | Advanced AI | Proactive concierge (opt-in nudges from saved searches and price changes) | consent model (T‑2040) |
| T‑5041 | P3 | Advanced AI | Cross-border discovery (PK diaspora → AE/PK listings, FX display) | T‑5013 |
| T‑5050 | P3 | Frozen modules | Deal lock through a licensed escrow partner; syndication for developers | owner: partner, legal |
| T‑5060 | P3 | Scale | Read replica routing, log/trace partitioning, search engine evaluation, when the capacity triggers in `capacity.md` are met | load triggers |

## Order
T‑5011 → T‑5012 → T‑5013a → T‑5013b → T‑5014 → T‑5015 → T‑5016; monetisation, partner and AI tracks follow owner decisions.

## Owner decisions (2026‑11‑30, round 5)
- T‑5014: permit, BRN and ORN all required to publish in AE (format-checked, per-market flag, off until launch).
- T‑5015: AE rents per year with cheques; cheque filter. Done (ADR‑088).
- T‑5013b: Arabic reviewer and paid eval runs approved.
- Aim: AE **staging readiness**; no launch date; legal review in parallel.

## Owner dependencies
- **Go-ahead and timing for the UAE launch**, and the local legal review (licensing, advertising permits, data protection, cheque/deposit wording).
- **Which licence numbers are mandatory** for AE agents, agencies and listings (BRN, ORN, Trakheesi/permit), and whether to check them against a registry (possibly paid).
- **Arabic copy review** by a native speaker for fixed replies and listing templates.
- **Launch agencies and listings** in the UAE.
- Pricing and payment provider for monetisation; partner agreements; escrow partner.
