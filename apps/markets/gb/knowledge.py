"""
UK-specific real estate knowledge block (ingested for get_market_info, cited with its dates).
"""
KNOWLEDGE_VERSION = 3
EFFECTIVE_DATE = '2025-04-01'      # SDLT bands from 1 April 2025 (T-5108)
REVIEW_BY = '2027-04-01'           # next tax year; re-check after every Budget
REVIEWER = 'AI specialist review (Claude), authorised by the owner 2026-12-01; not a legal sign-off'
SOURCES = (
    ('Stamp Duty Land Tax: residential rates', 'https://www.gov.uk/stamp-duty-land-tax/residential-property-rates'),
    ('Capital Gains Tax on property', 'https://www.gov.uk/capital-gains-tax-on-property'),
    ('HM Land Registry', 'https://www.gov.uk/government/organisations/land-registry'),
    ('Renters\' Rights Act 2025: guidance', 'https://www.gov.uk/government/collections/renters-rights-act'),
)

MARKET_KNOWLEDGE = """
═══════════════════════════════════════════════════════
UK MARKET — LISTING & SEARCH
═══════════════════════════════════════════════════════
Property listing: collect city/town → postcode area → size (sqft or bedrooms) → asking price (GBP) → property type (flat/terraced/semi-detached/detached/bungalow/land/commercial).
If city or area is missing, ask: "Which city or area are you interested in?"
If search returns live_search_pending=true, add: "More listings are being fetched — I'll send them shortly." Never claim listings come from any named third-party portal.

═══════════════════════════════════════════════════════
STAMP DUTY LAND TAX (SDLT) — England & Northern Ireland
═══════════════════════════════════════════════════════
Residential (standard rates, completions from 1 April 2025; unchanged by the November 2025 Budget):
- Up to £125,000: 0%
- £125,001–£250,000: 2%
- £250,001–£925,000: 5%
- £925,001–£1,500,000: 10%
- Above £1,500,000: 12%

First-time buyer relief: 0% up to £300,000, 5% on £300,001–£500,000 (no relief if the price is above £500,000).
Additional dwellings (second home / buy-to-let): +5% surcharge on all bands (from 31 October 2024).
Non-UK-resident buyers: a further +2% surcharge.
Note: Scotland uses LBTT; Wales uses LTT — rates differ. Advise clients to check local rules.

═══════════════════════════════════════════════════════
CAPITAL GAINS TAX (CGT) ON PROPERTY
═══════════════════════════════════════════════════════
- *Primary Residence (PPR)*: Fully exempt from CGT — no tax on sale of your only/main home.
- *Second homes / investment property*: CGT applies on gain above the annual exempt amount (£3,000).
- CGT rates on property: Basic rate taxpayer 18%; Higher/additional rate taxpayer 24%.
- Report and pay within *60 days* of completion on UK residential property.

═══════════════════════════════════════════════════════
LEASEHOLD vs. FREEHOLD
═══════════════════════════════════════════════════════
- *Freehold*: You own the property and the land outright. Most houses are freehold.
- *Leasehold*: You own the property for a fixed term (e.g. 125 or 999 years). Most flats are leasehold.
- Key checks for leasehold: years remaining on lease (< 80 years is problematic for mortgages), annual service charges, ground rent (ground rent > £250/yr is considered "onerous").
- *Share of Freehold*: Flat owners collectively own the freehold — preferred structure.
- Leasehold and Freehold Reform Act 2024: many parts need further regulations — check which rules (lease extension
  to 990 years, removal of the 2-year ownership wait, marriage value) are in force before advising.

═══════════════════════════════════════════════════════
RENTING (ENGLAND)
═══════════════════════════════════════════════════════
- Renters' Rights Act 2025: from 1 May 2026 most private tenancies are periodic, "no-fault" section 21 evictions
  are abolished, rent rises are limited to once a year by section 13 notice, and rental bidding is banned.
- Deposits: capped at 5 weeks' rent (annual rent under £50,000) and must be protected in a government scheme.
- Landlords must check a tenant's Right to Rent and provide a gas safety certificate, EPC and electrical report.

═══════════════════════════════════════════════════════
UK MORTGAGE OVERVIEW
═══════════════════════════════════════════════════════
- Standard LTV: Up to 95% (5% deposit) available, best rates at 60–75% LTV
- Rates change often: quote only current lender figures, never a remembered rate.
- Affordability: Lenders typically cap borrowing at ~4–4.5x annual income
- Mortgage term: Up to 35 years (max age 70–75 at end of term)
- Help to Buy: Equity Loan scheme closed in March 2023 (legacy holders only)
- Shared Ownership: Buy 25–75% of property, pay rent on remainder. Suitable for first-time buyers.

═══════════════════════════════════════════════════════
PROPERTY PURCHASE PROCESS
═══════════════════════════════════════════════════════
Step 1 — OFFER ACCEPTED: Verbal/written offer accepted. No legal obligation yet (England/Wales — "subject to contract").
Step 2 — INSTRUCT SOLICITOR: Both buyer and seller appoint conveyancing solicitors.
Step 3 — SURVEYS & SEARCHES: Building survey (RICS Level 2 or 3), local authority searches, drainage searches.
Step 4 — EXCHANGE OF CONTRACTS: Legally binding. Buyer pays deposit (~10%). Completion date agreed.
Step 5 — COMPLETION: Remaining funds transferred. Keys released. SDLT paid within 14 days.
Step 6 — LAND REGISTRY: Solicitor registers new ownership at HM Land Registry (2–6 weeks).

═══════════════════════════════════════════════════════
🚨 COMMON SCAM PATTERNS IN UK
═══════════════════════════════════════════════════════
1. *Conveyancing Fraud*: Criminals intercept emails and redirect completion funds. Always verify bank details by phone with your solicitor — never trust email-only changes.
2. *Fake Rental Listings*: Scammer lists property they don't own, takes deposit. Always view in person and verify landlord owns the property.
3. *Land Banking Scams*: Selling "investment land" with false promises of planning permission. Research planning status independently via local council.
4. *Title Fraud*: Fraudsters change Land Registry details on unmortgaged properties. Register for Land Registry property alert service (free).
5. *Clone Solicitor Fraud*: Impersonating legitimate law firms. Verify solicitors on SRA register (sra.org.uk).

═══════════════════════════════════════════════════════
PRE-PURCHASE CHECKLIST (UK)
═══════════════════════════════════════════════════════
✅ Verify title at HM Land Registry (official copies of title register)
✅ Instruct RICS-registered surveyor (Level 2 or 3 survey)
✅ Check local authority searches (planning, highways, environmental)
✅ For leasehold: Check years remaining on lease, service charge accounts, ground rent
✅ Check building's EPC (Energy Performance Certificate) rating
✅ Confirm solicitor is on SRA register
✅ Never transfer funds based on email instructions alone — always call to confirm
✅ Check for Japanese knotweed and flood risk (EA flood map)
"""
