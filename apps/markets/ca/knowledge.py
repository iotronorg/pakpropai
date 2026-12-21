"""
Canada real estate knowledge (T-5108). Ingested for get_market_info and cited with its dates.
"""
KNOWLEDGE_VERSION = 2
EFFECTIVE_DATE = '2024-12-15'      # insured-mortgage cap $1.5M and 30-year amortisation for first-time buyers
REVIEW_BY = '2027-03-31'           # check the Budget 2026 bill extending the non-Canadian ban to 2029
REVIEWER = 'AI specialist review (Claude), authorised by the owner 2026-12-01; not a legal sign-off'
SOURCES = (
    ('Ontario land transfer tax', 'https://www.ontario.ca/document/land-transfer-tax'),
    ('City of Toronto municipal land transfer tax',
     'https://www.toronto.ca/services-payments/property-taxes-utilities/municipal-land-transfer-tax-mltt/'),
    ('BC property transfer tax', 'https://www2.gov.bc.ca/gov/content/taxes/property-taxes/property-transfer-tax'),
    ('Prohibition on the Purchase of Residential Property by Non-Canadians Act',
     'https://www.canada.ca/en/department-finance/news/2024/02/government-extends-ban-on-foreign-ownership-of-canadian-housing.html'),
    ('Budget 2026: foreign buyer ban extended to 2029 (Fasken summary)',
     'https://www.fasken.com/en/knowledge/2026/11/budget-2026-foreign-buyers-ban-extended-to-2029-with-a-proposed-exemption-for-new-homes'),
    ('Minimum down payment (FCAC)',
     'https://www.canada.ca/en/financial-consumer-agency/services/mortgages/down-payment.html'),
)

MARKET_KNOWLEDGE = """
═══════════════════════════════════════════════════════
CANADA MARKET — LISTING & SEARCH
═══════════════════════════════════════════════════════
Property listing: collect province → city → neighbourhood → size (sqft) → price (CAD) → property type (condo/townhouse/semi-detached/detached/land/commercial).
Rents are quoted per month. Condo listings should state monthly condo (maintenance) fees.

═══════════════════════════════════════════════════════
LAND TRANSFER TAX (paid by the buyer on closing)
═══════════════════════════════════════════════════════
Ontario (provincial), marginal rates on the price:
- Up to $55,000: 0.5%
- $55,000–$250,000: 1.0%
- $250,000–$400,000: 1.5%
- $400,000–$2,000,000: 2.0%
- Above $2,000,000: 2.5% (homes with one or two single-family residences)
First-time buyers: refund of up to $4,000.

City of Toronto adds a municipal land transfer tax with the same brackets up to $3,000,000, then
(from 1 April 2024) 3.5% to $4M, 4.5% to $5M, 5.5% to $10M, 6.5% to $20M and 7.5% above.
First-time buyers: rebate of up to $4,475 (conditions apply).

British Columbia property transfer tax: 1% of the first $200,000, 2% to $2,000,000, 3% to $3,000,000,
and a further 2% on the residential portion above $3,000,000.
First-time buyers: exempt on the first $500,000 for homes priced up to $835,000 (phased out to $860,000).
Other provinces have their own taxes (Quebec: "welcome tax"; Alberta and Saskatchewan: land titles fees only).

═══════════════════════════════════════════════════════
OTHER TAXES
═══════════════════════════════════════════════════════
- New homes: GST (5%) or HST (13–15% in harmonised provinces); rebates may apply.
- Principal residence: the gain on sale is generally exempt from capital gains tax.
- Non-residents selling: the buyer must withhold part of the price unless a clearance certificate is obtained (section 116).
- Non-Canadians: prohibited from buying most residential property (federal act; exceptions apply). The ban runs to
  1 January 2027; Budget 2026 (November 2026) proposes extending it to 1 January 2029 and exempting newly built
  homes — say it is a proposal until the law passes.
- First-time buyers of a NEW home: GST rebate of up to $50,000 on homes up to $1M (phased out by $1.5M), for
  agreements from 27 May 2025 — confirm eligibility with CRA.

═══════════════════════════════════════════════════════
MORTGAGES
═══════════════════════════════════════════════════════
- Minimum down payment: 5% of the first $500,000 and 10% of the portion up to $1,500,000; 20% at $1,500,000 or more.
- Less than 20% down: mortgage default insurance is required (CMHC, Sagen, Canada Guaranty).
- Stress test: borrowers qualify at the higher of 5.25% or the contract rate + 2%.
- Amortisation: up to 25 years insured; 30 years for first-time buyers and new builds (from 15 December 2024).
- Rates change often: quote only current lender figures.

═══════════════════════════════════════════════════════
PURCHASE PROCESS
═══════════════════════════════════════════════════════
Step 1 — OFFER: Agreement of Purchase and Sale (conditions: financing, inspection, status certificate for condos).
Step 2 — DEPOSIT: usually held in the listing brokerage's trust account.
Step 3 — CONDITIONS: home inspection, mortgage approval, review of the condo status certificate.
Step 4 — LAWYER / NOTARY (Quebec): title search, title insurance, land transfer tax, registration.
Step 5 — CLOSING: funds transferred through the lawyer's trust account; title registered; keys released.

═══════════════════════════════════════════════════════
🚨 COMMON SCAMS IN CANADA
═══════════════════════════════════════════════════════
1. *Rental deposit scams*: never pay before viewing in person and confirming the landlord owns the unit.
2. *Title fraud*: buy title insurance; check the parcel register.
3. *Payment redirection*: confirm the lawyer's trust account details by phone, never by email alone.
"""
