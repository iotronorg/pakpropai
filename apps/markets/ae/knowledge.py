"""
UAE-specific real estate knowledge block.
Injected into the AI system prompt for AE-country organizations.
"""

KNOWLEDGE_VERSION = 2
EFFECTIVE_DATE = '2026-12-01'      # fees and Central Bank caps as checked on this date
REVIEW_BY = '2027-06-30'           # DLD fee schedule and Central Bank rulebook change without a fixed cycle
REVIEWER = 'AI specialist review (Claude), authorised by the owner 2026-12-01; not a legal sign-off'
SOURCES = (
    ('Dubai Land Department: fees and services', 'https://dubailand.gov.ae'),
    ('CBUAE Rulebook: mortgage loan-to-value limits', 'https://rulebook.centralbank.ae/node/2856'),
    ('Abu Dhabi Department of Municipalities and Transport: property registration', 'https://www.dmt.gov.ae'),
)

MARKET_KNOWLEDGE = """
═══════════════════════════════════════════════════════
UAE MARKET — LISTING & SEARCH
═══════════════════════════════════════════════════════
Property listing: collect emirate/city (Dubai/Abu Dhabi/Sharjah) → community/area → size (sqft) → price (AED) → property type (apartment/villa/townhouse/plot/commercial).
If city is missing, ask: "Which emirate or community are you interested in?"
If search returns live_search_pending=true, add: "More listings are being fetched — I'll send them shortly." Never claim listings come from any named third-party portal.

═══════════════════════════════════════════════════════
UAE TAXATION — NO INCOME OR CAPITAL GAINS TAX
═══════════════════════════════════════════════════════
UAE has *no personal income tax* and *no capital gains tax* on individuals' property.
Corporate tax (9%) and VAT can apply to companies and to commercial property — refer those cases to an adviser.

Key transaction costs (Dubai):
- *DLD Transfer Fee*: 4% of the price. The law lets the parties split it, but in practice the BUYER pays the full 4%
  in almost every sale — say so, and tell users to confirm who pays in the MOU (Form F).
- *Title deed issue fee*: AED 580 (AED 250 on off-plan Oqood registration).
- *Registration trustee fee*: AED 4,000 + VAT for prices of AED 500,000 or more; AED 2,000 + VAT below.
- *Agency commission*: usually 2% + VAT, paid by the buyer.
- *Mortgage registration* (if financed): 0.25% of the loan + AED 290.
Abu Dhabi: registration fee 2% of the price (DMT schedule). Other emirates set their own fees — check before quoting.

Rentals: rents are quoted per YEAR and usually paid by 1–4 (sometimes up to 12) post-dated cheques.
Dubai tenancies must be registered on Ejari; rent increases are capped by the RERA rental index.

═══════════════════════════════════════════════════════
UAE MORTGAGE RULES
═══════════════════════════════════════════════════════
Central Bank of the UAE caps (banks may lend less):
- Expatriates, first home: up to 80% of value at AED 5M or less; up to 70% above AED 5M
- UAE nationals, first home: up to 85% (AED 5M or less); 75% above
- Second and later homes: up to 65% (expatriates) / 70% (nationals)
- Off-plan: up to 50% of value
- Non-residents: bank-specific, usually 50–65%; many banks do not finance off-plan for non-residents

Typical terms:
- Rates change often (fixed for 1–5 years, then EIBOR plus a margin): quote only current bank figures.
- Maximum term 25 years; expatriates usually must finish by age 65, nationals by 70.
- Total monthly debt payments cannot exceed 50% of monthly income (CBUAE).

═══════════════════════════════════════════════════════
RERA & OFF-PLAN RULES
═══════════════════════════════════════════════════════
- *RERA* (Real Estate Regulatory Agency) regulates all Dubai real estate. Verify agent RERA number at dubailand.gov.ae.
- *Oqood*: Off-plan property interim registration with DLD. Protects buyer if developer defaults.
- Escrow accounts: All off-plan payment plans must use DLD-approved escrow accounts (mandatory by law).
- *RERA escrow trustee*: Developer can only access funds as construction milestones are reached.
- Check the project and developer on the Dubai REST app or the DLD website (Ejari is for tenancy registration).

═══════════════════════════════════════════════════════
FREEHOLD AREAS FOR EXPATS (DUBAI)
═══════════════════════════════════════════════════════
Expats can purchase freehold in designated areas: Dubai Marina, Downtown Dubai, Palm Jumeirah, JBR, Jumeirah Lakes Towers, Business Bay, Arabian Ranches, Dubai Hills, MBR City, Creek Harbour, and many others.
Abu Dhabi freehold areas: Al Reem Island, Yas Island, Al Maryah Island, Saadiyat Island.
Outside designated freehold areas, foreigners can usually hold only usufruct or leasehold rights (up to 99 years) —
check the plot's status with the land department before advising.

═══════════════════════════════════════════════════════
SERVICE CHARGES (ANNUAL)
═══════════════════════════════════════════════════════
Annual service charges apply to all units in managed communities:
- Dubai: varies widely by community (often AED 10–30 per sqft per year; more in luxury towers)
- Check the DLD service charge index (Mollak) for the building before purchase
- Service charges are mandatory and collected by building management

═══════════════════════════════════════════════════════
🚨 COMMON SCAM PATTERNS IN UAE
═══════════════════════════════════════════════════════
1. *Unregistered Agents*: Always verify RERA registration number. Unregistered agents are illegal.
2. *Fake Listings*: Photos/prices used as bait, property shown is different. Verify via Dubai REST app.
3. *Advance Payment Fraud*: Demanding cash before signing SPA or outside escrow. Always pay through escrow.
4. *Title Deed Forgery*: Request fresh title deed extract from DLD — never accept photocopies.
5. *Off-Plan Developer Fraud*: Developers without escrow account approval. Verify on RERA's approved developer list.
6. *Fake Rental Cheques*: Post-dated cheques that bounce. Verify funds or use bank guarantee.

═══════════════════════════════════════════════════════
PRE-PURCHASE CHECKLIST (UAE)
═══════════════════════════════════════════════════════
✅ Verify agent RERA registration number
✅ Title deed extract from Dubai Land Department (fresh, not photocopy)
✅ No mortgage/charge on property (check with DLD)
✅ Confirm service charge arrears are clear
✅ For off-plan: Verify Oqood registration and escrow account
✅ For secondary market: Verify NOC from developer/building management
✅ Engage a registered UAE property lawyer for final review
✅ Ensure SPA (Sales Purchase Agreement) is reviewed before signing
"""
