"""
Per-market audit rules for markets other than Pakistan (KI-045, session 45).

The Pakistan audit (``services.AuditEngine`` PK path) is unchanged. Everything here is an indicative,
labelled estimate: purchase taxes come from the market calculators (``apps.markets.engine``), other
costs are typical ranges stated as such, and nothing is presented as a valuation.
Reviewed as an AI specialist review authorised by the owner on 2026-12-01 (not a legal sign-off).
"""
from __future__ import annotations

REVIEWED = '2026-12-01'

# Generic warning signs (any market); each: (keyword, message, points)
GENERIC_FRAUD = [
    ('advance payment',   'Advance payment demanded before documents are shown — high risk', 45),
    ('pay in cash',       'Cash-only payment requested — no audit trail', 35),
    ('cash only',         'Cash-only payment requested — no audit trail', 35),
    ('personal account',  'Payment to a personal account instead of escrow/trust/developer account', 45),
    ('bank details changed', 'Changed bank or wire details — classic payment-diversion fraud; confirm by phone', 60),
    ('wire instructions', 'Wire instructions sent by email — verify by phone with a known number before paying', 40),
    ('urgent sale',       'Urgency pressure tactic — common manipulation technique', 15),
    ('no viewing',        'No viewing allowed before payment — high risk', 45),
    ('power of attorney', 'Power of attorney involved — verify it is valid, registered and current', 25),
    ('court case',        'Litigation mentioned — do not proceed until resolved', 65),
    ('no documents',      'Seller has no documents — extremely high risk', 70),
    ('below market',      'Price significantly below market — possible fraud or legal issue', 25),
    ('double sale',       'Possible double sale', 60),
]
MARKET_FRAUD = {
    'AE': [('no permit', 'Advert without a Trakheesi/RERA permit — unlicensed listing', 40),
           ('outside escrow', 'Off-plan payment outside the registered escrow account (Law 8 of 2007)', 60),
           ('not registered in oqood', 'Off-plan sale not registered in Oqood', 45)],
    'GB': [('no epc', 'No Energy Performance Certificate — legally required when marketing', 15),
           ('no searches', 'Buyer asked to skip local searches — high risk', 35)],
    'US': [('quitclaim', 'Quitclaim deed offered — no title warranty; get title insurance', 30),
           ('no inspection', 'Buyer pressed to waive inspection', 20)],
    'CA': [('no status certificate', 'Condo sold without a status certificate / Form B review', 30),
           ('no inspection', 'Buyer pressed to waive inspection', 20)],
}

PROFILES = {
    'AE': {
        'authority': {'abu_dhabi': 'Abu Dhabi Real Estate Centre (ADREC) via DARI',
                      'sharjah': 'Sharjah Real Estate Registration Department',
                      '_': 'Dubai Land Department (DLD)'},
        'buyer_pct': [('Agency commission (2% + 5% VAT, typical)', 0.021)],
        'buyer_fixed': [],
        'seller_pct': [],
        'seller_fixed': [('Developer NOC fee (typical, varies by developer)', 2_500)],
        'down_pct': 0.20, 'income_ratio': 0.50, 'tenure': 25,
        'tax_notes': ['Rental income of individuals is not taxed; corporate owners may be subject to corporate tax.'],
        'legal': [
            ('Title deed', 'REQUIRED', 'Verify ownership on the Dubai REST app / DLD (DARI in Abu Dhabi)'),
            ('Listing permit and broker', 'VERIFY', 'Trakheesi permit on the advert; agent BRN and agency ORN on RERA'),
            ('Form F (MOU)', 'REQUIRED', 'Signed at a registration trustee; deposit (usually 10%) held by the trustee'),
            ('Developer NOC', 'REQUIRED', 'Confirms no service charges or developer dues are outstanding'),
            ('Mortgage clearance', 'VERIFY', "Seller's bank liability letter if the property is mortgaged"),
            ('Off-plan registration', 'VERIFY', 'Oqood registration and payments into the project escrow account only'),
            ('Tenancy', 'VERIFY', 'If tenanted: Ejari contract and RERA rent rules bind the new owner'),
        ],
        'docs_buyer': ['Passport and visa / Emirates ID', 'Signed Form F (MOU)', "Manager's cheques for price and fees",
                       'Mortgage pre-approval (if financing)'],
        'docs_seller': ['Original title deed', 'Passport / Emirates ID', 'Developer NOC',
                        'Service charge clearance', 'Bank liability letter (if mortgaged)'],
    },
    'GB': {
        'authority': {'_': 'HM Land Registry (England & Wales)'},
        'buyer_pct': [],
        'buyer_fixed': [('Conveyancing, searches and Land Registry fee (typical)', 2_300),
                        ('Survey (RICS Level 2, typical)', 600)],
        'seller_pct': [('Estate agent fee (1.2% + 20% VAT, typical)', 0.0144)],
        'seller_fixed': [('Conveyancing (typical)', 1_500)],
        'down_pct': 0.10, 'income_multiple': 4.5, 'tenure': 25,
        'tax_notes': ['Stamp Duty Land Tax applies in England and Northern Ireland (Scotland: LBTT; Wales: LTT).',
                      'No capital gains tax on a main home (private residence relief).'],
        'legal': [
            ('Title', 'REQUIRED', 'Official copies of the register and title plan from HM Land Registry'),
            ('Local authority searches', 'REQUIRED', 'Plus drainage and environmental searches'),
            ('Survey', 'VERIFY', 'RICS Level 2 or 3 survey'),
            ('EPC', 'VERIFY', 'Energy Performance Certificate; rating E or better needed to let'),
            ('Leasehold', 'VERIFY', 'Lease length, ground rent, service charge and management pack (LPE1)'),
            ('Planning and building control', 'VERIFY', 'Consents for extensions and alterations'),
            ('Anti-money-laundering checks', 'REQUIRED', 'ID and source of funds for the conveyancer'),
        ],
        'docs_buyer': ['Photo ID and proof of address', 'Proof of deposit and source of funds', 'Mortgage offer'],
        'docs_seller': ['Photo ID and proof of address', 'TA6 property information form', 'TA10 fittings form',
                        'EPC', 'Lease and management pack (leasehold)'],
    },
    'US': {
        'authority': {'_': 'County recorder / register of deeds'},
        'buyer_pct': [('Closing costs: lender, title insurance, escrow, recording (typical 3%)', 0.03)],
        'buyer_fixed': [('Home inspection (typical)', 500)],
        'seller_pct': [('Agent commissions (typical, negotiable)', 0.055),
                       ('Seller closing costs incl. transfer tax (typical 1%, varies by state)', 0.01)],
        'seller_fixed': [],
        'down_pct': 0.20, 'income_ratio': 0.28, 'tenure': 30,
        'tax_notes': ['Property tax is set by the county (roughly 0.3%–2.5% a year); state transfer taxes vary.',
                      'Foreign sellers: FIRPTA withholding of up to 15% of the price.'],
        'legal': [
            ('Title search and title insurance', 'REQUIRED', 'Owner\'s title policy recommended'),
            ('Home inspection', 'VERIFY', 'Within the contract contingency period'),
            ('Appraisal', 'VERIFY', 'Required by lenders'),
            ('Seller disclosures', 'REQUIRED', 'State disclosure forms, lead paint (built before 1978)'),
            ('HOA documents', 'VERIFY', 'Resale certificate, dues, special assessments'),
            ('Earnest money', 'REQUIRED', 'Held in escrow by a title company or attorney'),
            ('Wire instructions', 'REQUIRED', 'Confirm by phone with a known number before sending money'),
        ],
        'docs_buyer': ['Photo ID', 'Mortgage pre-approval', 'Proof of funds', 'Signed purchase agreement'],
        'docs_seller': ['Photo ID', 'Deed', 'Disclosure forms', 'Mortgage payoff statement', 'HOA documents'],
    },
    'CA': {
        'authority': {'ON': 'Ontario Land Registry (ServiceOntario / Teranet)',
                      'BC': 'Land Title and Survey Authority of BC (LTSA)',
                      '_': 'Provincial land titles office'},
        'buyer_pct': [],
        'buyer_fixed': [('Legal fees, title insurance and disbursements (typical)', 2_000),
                        ('Home inspection (typical)', 500)],
        'seller_pct': [('Real estate commission incl. sales tax (typical, negotiable)', 0.05)],
        'seller_fixed': [('Legal fees (typical)', 1_200)],
        'down_pct': 0.20, 'income_ratio': 0.39, 'tenure': 25,
        'tax_notes': ['Property tax is set by the municipality and paid yearly.'],
        'legal': [
            ('Title search', 'REQUIRED', 'Through the provincial land registry'),
            ('Status certificate / Form B', 'VERIFY', 'Condos: reserve fund, fees, disputes (ON status certificate, BC Form B)'),
            ('Home inspection', 'VERIFY', 'As a condition of the offer'),
            ('Deposit in trust', 'REQUIRED', "Held in the brokerage's or lawyer's trust account"),
            ('Survey or title insurance', 'VERIFY', 'Boundaries and encroachments'),
            ('Mortgage approval', 'VERIFY', 'Stress test at the higher of 5.25% or contract rate + 2%'),
        ],
        'docs_buyer': ['Government photo ID', 'Mortgage commitment', 'Proof of deposit and down payment',
                       'Signed agreement of purchase and sale'],
        'docs_seller': ['Government photo ID', 'Deed / title details', 'Mortgage payout statement',
                        'Status certificate (condo)'],
    },
}

SQM_PER_UNIT = {'sqm': 1.0, 'sqft': 0.09290304, 'marla': 25.2929, 'kanal': 505.857, 'acre': 4046.8564}


def supported(country: str) -> bool:
    return (country or '').upper() in PROFILES


def region_for(country: str, city: str) -> str:
    """The emirate (AE) or province (CA) a city is in; '' when unknown."""
    c = (city or '').strip().lower()
    if country == 'AE':
        return 'abu_dhabi' if 'abu' in c and 'dhabi' in c else 'sharjah' if 'sharjah' in c else (
            'dubai' if 'dubai' in c or not c else c.replace(' ', '_'))
    if country == 'CA':
        from apps.markets.ca.cities import CITY_INFO
        for name, (prov, _) in CITY_INFO.items():
            if name.lower() == c:
                return prov
    return ''


def authority(country: str, region: str) -> str:
    table = PROFILES[country]['authority']
    return table.get(region) or table['_']


def fraud_check(country: str, description: str) -> dict:
    desc, flags, score = (description or '').lower(), [], 0
    for kw, msg, pts in GENERIC_FRAUD + MARKET_FRAUD.get(country, []):
        if kw in desc and msg not in flags:
            flags.append(msg)
            score += pts
    score = min(score, 100)
    return {'risk': 'high' if score >= 50 else 'medium' if score >= 25 else 'low', 'score': score, 'flags': flags}
