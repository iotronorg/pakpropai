"""
Audit Engine — generates a full structured property audit report.
Uses Pakistani real-estate benchmarks hardcoded at module level.
No AI calls — pure deterministic scoring; fast and free.
"""
import math
import logging

from apps.markets.pk import CURRENCY as PK_CURRENCY
from apps.markets.pk import COUNTRY as PK_COUNTRY

logger = logging.getLogger(__name__)

AUDIT_DISCLAIMER = (
    "Not a valuation. This report is an automated, indicative estimate calculated "
    "from benchmark price ranges and the details you provided. It has not been "
    "prepared by a licensed valuer, has not inspected the property, and is not "
    "legal, tax, financial or investment advice. Verify title, approvals and price "
    "independently before any transaction."
)

_SOURCE_LABELS = {
    'admin_configured': 'benchmark table maintained by the platform administrator',
    'built_in_default': 'built-in default benchmark ranges (not market data)',
    'unknown':          'benchmark ranges of unknown origin',
}
_MATCH_LABELS = {
    'city_and_area': 'matched to this city and area',
    'city':          'city-level average (no area-specific benchmark)',
    'global':        'generic fallback (no benchmark for this city)',
    'unknown':       'match level unknown',
}


def provenance_label(audit_data: dict) -> str:
    """One-line, human-readable basis for the figures in an audit."""
    prov = audit_data.get('provenance') or {}
    src = _SOURCE_LABELS.get(prov.get('benchmark_source', 'unknown'), _SOURCE_LABELS['unknown'])
    match = _MATCH_LABELS.get(prov.get('benchmark_match', 'unknown'), _MATCH_LABELS['unknown'])
    return f"Figures are estimates from the {src}, {match}; property value as provided by you."


# ─── Benchmarks ───────────────────────────────────────────────────────────────
# Keys:  price_per_marla range (PKR min, max),
#        rental yield %,
#        annual appreciation %,
#        avg months to sell,
#        area_approved (True/False/None)

BENCHMARKS = {
    'lahore': {
        'dha':        {'ppm': (4_000_000, 12_000_000), 'yield_pct': 3.5, 'appr_pct': 12, 'liq_months': 2,  'approved': True},
        'bahria':     {'ppm': (2_500_000,  5_000_000), 'yield_pct': 4.5, 'appr_pct': 15, 'liq_months': 2,  'approved': True},
        'gulberg':    {'ppm': (5_000_000, 15_000_000), 'yield_pct': 3.0, 'appr_pct':  8, 'liq_months': 3,  'approved': True},
        'model town': {'ppm': (3_000_000,  8_000_000), 'yield_pct': 3.5, 'appr_pct':  8, 'liq_months': 4,  'approved': True},
        'johar town': {'ppm': (2_000_000,  4_000_000), 'yield_pct': 4.0, 'appr_pct': 10, 'liq_months': 3,  'approved': True},
        'wapda town': {'ppm': (1_800_000,  3_500_000), 'yield_pct': 4.5, 'appr_pct':  9, 'liq_months': 4,  'approved': True},
        'default':    {'ppm': (1_500_000,  3_000_000), 'yield_pct': 4.0, 'appr_pct':  8, 'liq_months': 5,  'approved': None},
    },
    'islamabad': {
        'dha':        {'ppm': (6_000_000, 20_000_000), 'yield_pct': 3.0, 'appr_pct': 10, 'liq_months': 3,  'approved': True},
        'bahria':     {'ppm': (3_000_000,  7_000_000), 'yield_pct': 4.0, 'appr_pct': 12, 'liq_months': 2,  'approved': True},
        'f-7':        {'ppm': (10_000_000, 30_000_000), 'yield_pct': 2.5, 'appr_pct':  6, 'liq_months': 6,  'approved': True},
        'e-7':        {'ppm': (8_000_000, 25_000_000), 'yield_pct': 2.5, 'appr_pct':  6, 'liq_months': 6,  'approved': True},
        'g-11':       {'ppm': (3_000_000,  6_000_000), 'yield_pct': 4.0, 'appr_pct':  8, 'liq_months': 4,  'approved': True},
        'default':    {'ppm': (2_000_000,  5_000_000), 'yield_pct': 4.0, 'appr_pct':  8, 'liq_months': 4,  'approved': None},
    },
    'karachi': {
        'dha':        {'ppm': (5_000_000, 15_000_000), 'yield_pct': 4.0, 'appr_pct':  8, 'liq_months': 3,  'approved': True},
        'bahria':     {'ppm': (2_000_000,  5_000_000), 'yield_pct': 5.0, 'appr_pct': 10, 'liq_months': 3,  'approved': True},
        'clifton':    {'ppm': (8_000_000, 25_000_000), 'yield_pct': 3.5, 'appr_pct':  7, 'liq_months': 5,  'approved': True},
        'gulshan':    {'ppm': (2_000_000,  5_000_000), 'yield_pct': 4.5, 'appr_pct':  7, 'liq_months': 4,  'approved': True},
        'defence':    {'ppm': (5_000_000, 15_000_000), 'yield_pct': 4.0, 'appr_pct':  8, 'liq_months': 3,  'approved': True},
        'default':    {'ppm': (1_500_000,  4_000_000), 'yield_pct': 4.5, 'appr_pct':  7, 'liq_months': 5,  'approved': None},
    },
    'rawalpindi': {
        'bahria':     {'ppm': (2_500_000,  6_000_000), 'yield_pct': 4.5, 'appr_pct': 12, 'liq_months': 3,  'approved': True},
        'dha':        {'ppm': (4_000_000, 10_000_000), 'yield_pct': 3.5, 'appr_pct': 10, 'liq_months': 3,  'approved': True},
        'satellite':  {'ppm': (1_500_000,  3_000_000), 'yield_pct': 4.5, 'appr_pct':  8, 'liq_months': 5,  'approved': True},
        'default':    {'ppm': (1_000_000,  2_500_000), 'yield_pct': 4.5, 'appr_pct':  8, 'liq_months': 6,  'approved': None},
    },
    'default': {
        'default':    {'ppm': (1_000_000,  3_000_000), 'yield_pct': 4.0, 'appr_pct':  8, 'liq_months': 6,  'approved': None},
    },
}


def _tag(bench: dict, source: str, match: str) -> dict:
    """Copy a benchmark entry and record where it came from (FR-VAL-004)."""
    out = dict(bench)
    out['_provenance'] = {'source': source, 'match': match}
    return out


def _get_benchmark(city: str, location: str, country: str = PK_COUNTRY) -> dict | None:
    """
    Return the best-matching benchmark entry for (city, location).
    Queries the DB (admin-configurable) first; falls back to hardcoded defaults.
    DB lookup order: city+location match → city default → global default → hardcoded.
    """
    city_key = city.lower().strip()
    loc_key = location.lower().strip()

    try:
        from apps.audit.models import AuditBenchmark
        rows = list(
            AuditBenchmark.objects.filter(
                country=country,
                city__in=[city_key, 'default'],
                is_active=True,
            )
        )
        if rows:
            city_rows = [r for r in rows if r.city == city_key]
            # Prefer city-specific location match
            for r in city_rows:
                if r.location_key != 'default' and r.location_key in loc_key:
                    return _tag(r.to_dict(), 'admin_configured', 'city_and_area')
            # City-level default
            for r in city_rows:
                if r.location_key == 'default':
                    return _tag(r.to_dict(), 'admin_configured', 'city')
            # Global default from DB
            for r in rows:
                if r.city == 'default' and r.location_key == 'default':
                    return _tag(r.to_dict(), 'admin_configured', 'global')
    except Exception:
        pass
    if country != PK_COUNTRY:
        return None                   # no built-in figures outside Pakistan (KI-045): nothing invented

    # ── Hardcoded fallback (used when DB is empty or unavailable) ──────────────
    city_data = BENCHMARKS.get(city_key, BENCHMARKS['default'])
    for bench_key, bench_val in city_data.items():
        if bench_key == 'default':
            continue
        if bench_key in loc_key:
            return _tag(bench_val, 'built_in_default', 'city_and_area')
    if 'default' in city_data and city_key in BENCHMARKS:
        return _tag(city_data['default'], 'built_in_default', 'city')
    return _tag(BENCHMARKS['default']['default'], 'built_in_default', 'global')


def _listing_comparables(city, property_type, area_sqm, currency, value) -> dict:
    """Asking price per m² of comparable live listings (T-4020, provenance ``listing_asking_price``).

    Shown beside the benchmark figures, never mixed into them; never fails the audit.
    """
    try:
        from apps.markets.services import get_market
        from apps.properties import price_context as PC
        from apps.properties.models import Property
        from apps.properties.taxonomy import category_for_property_type
        category = category_for_property_type((property_type or '').lower())
        country = 'PK' if (currency or PK_CURRENCY).upper() == PK_CURRENCY else ''   # PK pack (KI-045)
        if not country:
            return {'available': False, 'reason': 'market_not_supported'}
        info = get_market(country)
        return PC.context(country=country, city=city, currency=currency or PK_CURRENCY, size_m2=area_sqm,
                          category=category if category in Property.Category.values else None,
                          asking_price=value or None,
                          market_name=getattr(info, 'name', '') or country)
    except Exception:
        logger.exception('audit: listing comparables failed')
        return {'available': False, 'reason': 'error'}


# ─── Fraud patterns (copied from apps/ai/tools.py to avoid circular imports) ──

_FRAUD_PATTERNS = [
    ('advance payment',      'Advance payment demanded before documents shown — HIGH RISK',       45),
    ('token first',          'Token money demanded before any documents — Major red flag',         35),
    ('overseas',             'Overseas seller — NEVER send money without verified local presence', 25),
    ('urgent sale',          'Urgency pressure tactic — common manipulation technique',            15),
    ('kachhi file',          'Kachhi (unallocated) file — verify allocation with authority',        55),
    ('kachi file',           'Kachhi (unallocated) file — verify allocation with authority',        55),
    ('file not allotted',    'File not yet allotted — speculative, high risk',                     50),
    ('power of attorney',    'PoA involved — verify it is valid, registered, and not expired',     25),
    ('court case',           'Court litigation mentioned — DO NOT buy until resolved',              65),
    ('no fard',              'Seller unable to provide Fard — serious red flag',                    55),
    ('no documents',         'Seller has no documents — extremely high risk',                       70),
    ('below market',         'Price significantly below market — possible fraud or legal issue',    25),
    ('double sale',          'Possible double sale scenario',                                       60),
    ('no noc',               'No NOC from authority — registration cannot complete',                40),
    ('society not approved', 'Non-approved society — no LDA/CDA NOC',                              50),
]


def _run_fraud_check(description: str) -> dict:
    desc = description.lower()
    flags = []
    score = 0
    for keyword, flag_msg, risk_pts in _FRAUD_PATTERNS:
        if keyword in desc:
            if flag_msg not in flags:
                flags.append(flag_msg)
                score += risk_pts
    score = min(score, 100)
    risk = 'high' if score >= 50 else 'medium' if score >= 25 else 'low'
    return {'risk': risk, 'score': score, 'flags': flags}


# ─── Audit Engine ─────────────────────────────────────────────────────────────

class AuditEngine:

    @classmethod
    def run(
        cls,
        city: str,
        location: str,
        property_type: str,
        estimated_value: int = None,
        value_currency: str = PK_CURRENCY,  # the engine is PK market-pack logic (KI-045)
        area_sqm: float = None,
        area_marla: float = None,
        owner_name: str = '',
        description: str = '',
        phone: str = '',
        # Legacy alias kept for backward compatibility
        estimated_value_pkr: int = None,
        country: str = '',
    ) -> dict:
        """
        Generate a full structured property audit report.
        Returns a large dict with overview, scores, market_analysis,
        financial_analysis, legal_checklist, fraud_indicators,
        role_insights, and recommendations sections.
        """
        # Resolve legacy param
        if estimated_value is None and estimated_value_pkr is not None:
            estimated_value = estimated_value_pkr
        if estimated_value is None:
            estimated_value = 0
        country = _audit_country(country, value_currency, city)
        if country != PK_COUNTRY:
            from . import markets as M
            if M.supported(country):
                return _run_market(country, city=city, location=location, property_type=property_type,
                                   value=int(estimated_value), currency=(value_currency or '').upper(),
                                   area_sqm=area_sqm, area_marla=area_marla, owner_name=owner_name,
                                   description=description)

        # Canonical area: prefer area_sqm; derive from area_marla if needed
        _SQM_PER_MARLA = 25.2929
        if area_sqm is None and area_marla is not None:
            area_sqm = float(area_marla) * _SQM_PER_MARLA
        if area_sqm is not None:
            area_sqm = float(area_sqm)
            if area_marla is None and area_sqm > 0:         # web audits send m² only (KI-045)
                area_marla = round(area_sqm / _SQM_PER_MARLA, 2)

        bench = _get_benchmark(city, location)
        # Label money in the unit it is in: value-derived figures in value_currency,
        # benchmark-derived ones in the benchmark's currency (T-1050b).
        cur = (value_currency or PK_CURRENCY).upper()
        bench_cur = (bench.get('currency') or PK_CURRENCY).upper()
        loc_lower = location.lower()
        city_lower = city.lower()
        desc_lower = description.lower()
        ptype_lower = property_type.lower()

        # ── Basic derived values ──────────────────────────────────────────────
        price_per_marla = (
            int(estimated_value / float(area_marla)) if area_marla and float(area_marla) > 0 else None
        )
        ppm_min, ppm_max = bench['ppm']
        market_avg_ppm = int((ppm_min + ppm_max) / 2)
        appr_pct = bench['appr_pct']
        yield_pct = bench['yield_pct']
        liq_months = bench['liq_months']
        area_approved = bench['approved']

        # price vs market
        if price_per_marla and area_marla:
            pct_diff = ((price_per_marla - market_avg_ppm) / market_avg_ppm) * 100
        elif area_marla:
            pct_diff = 0.0
        else:
            pct_diff = 0.0

        if pct_diff > 15:
            price_vs_market = 'ABOVE MARKET'
        elif pct_diff < -15:
            price_vs_market = 'BELOW MARKET'
        else:
            price_vs_market = 'FAIR'

        # fair value range
        if area_marla and float(area_marla) > 0:
            fair_min = int(ppm_min * float(area_marla))
            fair_max = int(ppm_max * float(area_marla))
        else:
            fair_min = ppm_min
            fair_max = ppm_max

        # ── Risk Score ────────────────────────────────────────────────────────
        risk = 2

        if price_per_marla:
            over_pct = pct_diff
            if over_pct > 30:
                risk += 3
            elif over_pct > 15:
                risk += 2
        else:
            risk += 1  # unknown area / no marla given

        scam_keywords = ['advance', 'kachi file', 'kachhi file', 'court case', 'no documents', 'overseas']
        scam_hits = 0
        for kw in scam_keywords:
            if kw in desc_lower:
                scam_hits += 2
                if scam_hits >= 4:
                    break
        risk += min(scam_hits, 4)

        if 'under construction' in desc_lower or 'under_construction' in ptype_lower:
            risk += 1

        positive_keywords = ['verified', 'approved', 'dha', 'bahria']
        for kw in positive_keywords:
            if kw in desc_lower or kw in loc_lower:
                risk -= 1

        risk = max(1, min(10, risk))

        # ── Investment Grade ──────────────────────────────────────────────────
        if risk <= 3 and area_approved is True:
            grade = 'A'
            grade_label = 'Excellent — Prime investment, strong fundamentals'
        elif risk <= 5 or area_approved is True:
            grade = 'B'
            grade_label = 'Good — Solid investment with moderate risk'
        elif risk <= 7:
            grade = 'C'
            grade_label = 'Fair — Invest with caution, verify all documents'
        else:
            grade = 'D'
            grade_label = 'Poor — High risk, major red flags detected'

        # ── Liquidity Score ───────────────────────────────────────────────────
        if liq_months <= 2:
            liq = 9
        elif liq_months == 3:
            liq = 7
        elif liq_months == 4:
            liq = 6
        elif liq_months == 5:
            liq = 5
        else:
            liq = 4

        if 'commercial' in ptype_lower:
            liq = max(1, liq - 2)

        # ── Verdict ───────────────────────────────────────────────────────────
        if grade == 'A' and risk <= 3:
            verdict = 'BUY'
            verdict_reason = (
                f"Strong fundamentals in {location}, {city}. "
                f"Approved area, competitive price, high liquidity. Proceed after standard due diligence."
            )
        elif grade == 'B' and risk <= 5:
            verdict = 'CONSIDER'
            verdict_reason = (
                f"Decent opportunity in {location}, {city}. "
                f"Moderate risk profile. Verify documents thoroughly before commitment."
            )
        elif grade == 'C':
            verdict = 'CAUTION'
            verdict_reason = (
                f"Multiple risk factors present. {location}, {city} requires careful due diligence. "
                f"Consult a property lawyer before proceeding."
            )
        else:
            verdict = 'AVOID'
            verdict_reason = (
                f"High risk profile detected for this property in {location}, {city}. "
                f"Significant concerns need resolution before any payment."
            )

        risk_label = 'LOW' if risk <= 3 else 'MEDIUM' if risk <= 6 else 'HIGH'
        risk_color = 'GREEN' if risk <= 3 else 'YELLOW' if risk <= 6 else 'RED'
        liq_label = 'High' if liq >= 8 else 'Medium' if liq >= 5 else 'Low'

        # ── Financial Analysis ────────────────────────────────────────────────
        val = estimated_value

        # Reviewed 2026-12-01 (session 45): Finance Act 2026, Punjab stamp duty 1% (April 2026).
        from apps.markets.pk.tax import PakistanFBRCalculator
        _fbr = PakistanFBRCalculator()
        stamp_duty = int(val * 0.01)
        reg_fee = _fbr.calculate_withholding_tax(val, 'filer', side='buyer').wht_amount   # 236K buyer advance tax
        legal_fees_buyer = 50_000
        agent_comm = int(val * 0.01)
        true_cost_total = val + stamp_duty + reg_fee + legal_fees_buyer + agent_comm

        wht_seller = _fbr.calculate_withholding_tax(val, 'filer', side='seller').wht_amount   # 236C
        legal_fees_seller = 30_000
        net_seller = val - wht_seller - agent_comm - legal_fees_seller

        # Tax table (Section 7E withdrawn from tax year 2027; CGT flat 15% for filers on property bought
        # from July 2024, whatever the holding period)
        gain_assumed = int(val * 0.15)
        tax_7e_filer = 0
        tax_7e_nonfiler = 0
        cgt_1yr = cgt_2yr = cgt_3yr = cgt_4yr = int(gain_assumed * 0.15)
        wht_filer = wht_seller
        wht_nonfiler = _fbr.calculate_withholding_tax(val, 'non_filer', side='seller').wht_amount

        # Rental
        monthly_rent = int(val * yield_pct / 100 / 12)
        annual_rental = monthly_rent * 12
        gross_yield = yield_pct
        net_yield = round(gross_yield * 0.85, 2)

        # Loan to buy (indicative: KIBOR ~11.5–12% + spread, 2026)
        rate = 0.145
        monthly_rate = rate / 12
        n = 20 * 12
        loan_amt = int(val * 0.70)
        down_pmt = int(val * 0.30)
        emi = int(loan_amt * (monthly_rate * (1 + monthly_rate) ** n) / ((1 + monthly_rate) ** n - 1))
        min_income = int(emi / 0.5)

        # ROI projections
        def _future_value(v, rate_pct, years):
            fv = int(v * (1 + rate_pct / 100) ** years)
            gain = fv - v
            gain_pct = round((gain / v) * 100, 1)
            return {'value': fv, 'gain': gain, 'gain_pct': gain_pct}

        roi_1yr = _future_value(val, appr_pct, 1)
        roi_3yr = _future_value(val, appr_pct, 3)
        roi_5yr = _future_value(val, appr_pct, 5)

        # ── Legal Checklist ───────────────────────────────────────────────────
        if 'dha' in loc_lower:
            reg_authority = 'DHA Offices'
        elif 'bahria' in loc_lower:
            reg_authority = 'Bahria Town Office'
        elif 'cda' in loc_lower or city_lower == 'islamabad':
            reg_authority = 'CDA (Capital Development Authority)'
        else:
            reg_authority = 'Sub-Registrar / PLRA'

        noc_note = (
            'NOC from DHA required before transfer.' if 'dha' in loc_lower
            else 'NOC from Bahria Town office required.' if 'bahria' in loc_lower
            else 'NOC from LDA/CDA/RDA required for approved societies.'
        )
        approval_note = (
            f"{location} is an approved housing scheme." if area_approved is True
            else 'Verify approval status with local development authority (LDA/CDA/RDA).'
        )

        legal_items = [
            {'label': 'Society/Authority Approval', 'status': 'VERIFY', 'note': approval_note},
            {'label': 'Fard / Ownership Record', 'status': 'REQUIRED', 'note': 'Get from PLRA/CDA/DDA'},
            {'label': 'CNIC Verification', 'status': 'REQUIRED', 'note': 'Seller CNIC must match all docs'},
            {'label': 'No Objection Certificate (NOC)', 'status': 'VERIFY', 'note': noc_note},
            {'label': 'Court / Litigation Check', 'status': 'REQUIRED', 'note': 'Check local civil courts'},
            {'label': 'Utility Dues Clearance', 'status': 'VERIFY', 'note': 'WAPDA, SNGPL, PTCL bills'},
            {'label': 'Capital Value Tax Clearance', 'status': 'REQUIRED', 'note': 'CVT receipt from FBR'},
            {'label': 'Transfer/Mutation (Intiqal)', 'status': 'REQUIRED', 'note': 'Must be done at Sub-Registrar'},
        ]

        docs_buyer = [
            'Original CNIC (buyer + 2 witnesses)',
            'Passport-size photographs (4)',
            'Bank statement (6 months)',
            'Payment proof / bank draft',
            'Sale Deed / Agreement to Sell (stamped)',
            'Fard (ownership record)',
            'NOC from housing authority (if applicable)',
            'Tax clearance certificate (FBR)',
        ]
        docs_seller = [
            'Original CNIC',
            'Original Fard / Title Deed',
            'Original allotment letter (if applicable)',
            'All previous sale deeds / chain of title',
            'NOC from housing authority',
            'Utility bill clearance certificates',
            'CVT (Capital Value Tax) payment receipt',
            'NTN (National Tax Number) certificate',
        ]

        # ── Fraud Indicators ──────────────────────────────────────────────────
        fraud = _run_fraud_check(description)

        # ── Role Insights ─────────────────────────────────────────────────────
        if pct_diff > 10:
            negotiation_tip = 'Property is above market — negotiate down 10-15%.'
        elif pct_diff < -10:
            negotiation_tip = 'Property is below market — act quickly.'
        else:
            negotiation_tip = 'Price is fair — minor negotiation of 3-5% is reasonable.'

        buyer_action_items = [
            f"Get Fard from {reg_authority} before paying any token",
            'Verify seller CNIC matches all property documents',
            f"True cost including all taxes and fees: {cur} {true_cost_total:,}",
            f"Plan for 30% down payment: {cur} {down_pmt:,}",
        ]

        if verdict == 'BUY':
            buyer_action_items.append('Strong buy signal — move quickly, this area has high demand')
        elif verdict == 'AVOID':
            buyer_action_items.append('Major red flags — consult a property lawyer before any payment')

        seller_action_items = [
            'Collect all original documents: Fard, allotment letter, chain of title',
            'Get utility clearance certificates before listing',
            'Be on the FBR Active Taxpayer List: advance tax on a sale is 2.75% instead of 11.5%',
            f"List at {bench_cur} {fair_max:,} based on area benchmark",
        ]

        best_time_to_sell = (
            'No holding-period benefit for property bought after June 2024 (CGT 15% flat for filers)'
            if risk <= 5
            else 'Resolve legal concerns before listing'
        )

        dev_potential = (
            'High development potential — approved area with strong infrastructure'
            if area_approved is True
            else 'Moderate potential — verify approval status and utility availability'
        )

        if 'house' in ptype_lower or 'residential' in ptype_lower or 'plot' in ptype_lower:
            permissible_floors = 'Ground + 2 floors (residential zone)'
        elif 'commercial' in ptype_lower:
            permissible_floors = 'Ground + 4–6 floors (commercial zone)'
        else:
            permissible_floors = 'Ground + 2 floors (subject to local building bylaws)'

        # Context-specific third recommendation
        if fraud['risk'] == 'high':
            third_action = 'HIGH FRAUD RISK — Do not transfer any payment until all documents are independently verified'
        elif verdict == 'AVOID':
            third_action = 'Consult a registered property lawyer before proceeding with this transaction'
        elif price_vs_market == 'ABOVE MARKET':
            third_action = f"Negotiate price down — property is {abs(pct_diff):.1f}% above market rate"
        elif area_approved is None:
            third_action = 'Verify area approval status with local development authority (LDA/CDA/RDA)'
        else:
            third_action = f"Check ROI: expected {appr_pct}% annual appreciation — 5-year projection {cur} {roi_5yr['value']:,}"

        green_flags = []
        red_flags = []

        if area_approved is True:
            green_flags.append(f'{location} is an LDA/CDA approved area')
        if liq <= 2:
            green_flags.append('High liquidity — properties in this area sell within 2 months')
        if appr_pct >= 12:
            green_flags.append(f'{appr_pct}% annual appreciation — strong capital growth market')
        if price_vs_market == 'BELOW MARKET':
            green_flags.append(f"Price is {abs(pct_diff):.1f}% below market — potential deal")
        if grade in ('A', 'B'):
            green_flags.append(f'Investment Grade {grade} — {grade_label}')

        if fraud['flags']:
            red_flags.extend(fraud['flags'][:3])
        if price_vs_market == 'ABOVE MARKET':
            red_flags.append(f"Price is {pct_diff:.1f}% above market rate — overpaying risk")
        if area_approved is None:
            red_flags.append('Area approval status unverified — check with local authority')
        if risk >= 7:
            red_flags.append(f'High risk score ({risk}/10) — proceed with extreme caution')

        comparables = _listing_comparables(city, property_type, area_sqm, value_currency, estimated_value)

        # ── Final Assembly ────────────────────────────────────────────────────
        return {
            'listing_comparables': comparables,
            'provenance': {
                'engine': 'deterministic_benchmark_v1',   # no AI model involved
                'benchmark_source': bench.get('_provenance', {}).get('source', 'unknown'),
                'benchmark_match': bench.get('_provenance', {}).get('match', 'unknown'),
                'value_basis': 'user_provided',
                'is_valuation': False,
                'disclaimer': AUDIT_DISCLAIMER,
            },
            'overview': {
                'city': city,
                'location': location,
                'property_type': property_type,
                'area_marla': float(area_marla) if area_marla else None,
                'area_sqm': round(area_sqm, 2) if area_sqm else None,
                'estimated_value': estimated_value,
                'value_currency': value_currency,
                # Legacy field — kept for backward compat; None for non-PKR audits
                'estimated_value_pkr': estimated_value if cur == PK_CURRENCY else None,
                'owner_name': owner_name,
                'price_per_marla': price_per_marla,
            },
            'scores': {
                'risk_score': risk,
                'risk_label': risk_label,
                'risk_color': risk_color,
                'investment_grade': grade,
                'investment_grade_label': grade_label,
                'liquidity_score': liq,
                'liquidity_label': liq_label,
                'verdict': verdict,
                'verdict_reason': verdict_reason,
            },
            'market_analysis': {
                'benchmark_ppm_min': ppm_min,
                'benchmark_ppm_max': ppm_max,
                'your_ppm': price_per_marla,
                'market_avg_ppm': market_avg_ppm,
                'price_vs_market': price_vs_market,
                'price_vs_market_pct': round(pct_diff, 1),
                'area_approved': area_approved,
                'comparable_listings': [],
                'estimated_fair_value_min': fair_min,
                'estimated_fair_value_max': fair_max,
                'benchmark_currency': bench_cur,
            },
            'financial_analysis': {
                'estimated_value': val,
                'value_currency': value_currency,
                'true_cost_buyer': {
                    'asking_price': val,
                    'stamp_duty': stamp_duty,
                    'registration_fee': reg_fee,
                    'legal_fees': legal_fees_buyer,
                    'agent_commission': agent_comm,
                    'total': true_cost_total,
                },
                'net_in_hand_seller': {
                    'asking_price': val,
                    'withholding_tax': wht_seller,
                    'agent_commission': agent_comm,
                    'legal_fees': legal_fees_seller,
                    'net': net_seller,
                },
                'tax_table': {
                    '7e_annual_filer': tax_7e_filer,
                    '7e_annual_nonfiler': tax_7e_nonfiler,
                    'cgt_1yr_filer': cgt_1yr,
                    'cgt_2yr_filer': cgt_2yr,
                    'cgt_3yr_filer': cgt_3yr,
                    'cgt_4yr_plus_filer': cgt_4yr,
                    'wht_filer': wht_filer,
                    'wht_nonfiler': wht_nonfiler,
                    'stamp_duty_estimate': stamp_duty,
                },
                'rental_analysis': {
                    'estimated_monthly_rent': monthly_rent,
                    'annual_rental_income': annual_rental,
                    'gross_yield_pct': float(gross_yield),
                    'rental_tax_pct': 15.0,
                    'net_yield_pct': float(net_yield),
                },
                'loan_to_buy': {
                    'min_monthly_income_needed': min_income,
                    'estimated_emi': emi,
                    'down_payment_30pct': down_pmt,
                },
                'roi_projections': {
                    '1_year': roi_1yr,
                    '3_year': roi_3yr,
                    '5_year': roi_5yr,
                },
            },
            'legal_checklist': {
                'items': legal_items,
                'required_documents_buyer': docs_buyer,
                'required_documents_seller': docs_seller,
                'registration_authority': reg_authority,
            },
            'fraud_indicators': {
                'risk': fraud['risk'],
                'score': fraud['score'],
                'flags': fraud['flags'],
            },
            'role_insights': {
                'buyer': {
                    'summary': (
                        f"This {property_type} in {location}, {city} is priced at {cur} {val:,}. "
                        f"True cost including taxes and fees is {cur} {true_cost_total:,}."
                    ),
                    'action_items': buyer_action_items,
                    'negotiation_tip': negotiation_tip,
                },
                'seller': {
                    'summary': (
                        f"Your {property_type} in {location}, {city} is valued at {cur} {val:,}. "
                        f"After WHT and fees, net-in-hand is {cur} {net_seller:,}."
                    ),
                    'optimal_asking_price': f"{bench_cur} {fair_max:,} (based on {location} market rates)",
                    'best_time_to_sell': best_time_to_sell,
                    'action_items': seller_action_items,
                },
                'agent': {
                    'commission_pkr': agent_comm,
                    'pitch': (
                        f"{area_marla}M {property_type} in {location}, {city}. "
                        f"{cur} {val:,}. Grade {grade} investment. {verdict}."
                        if area_marla
                        else f"{property_type} in {location}, {city}. "
                             f"{cur} {val:,}. Grade {grade} investment. {verdict}."
                    ),
                    'deal_readiness': 'HIGH' if risk <= 3 else 'MEDIUM' if risk <= 6 else 'LOW',
                    'buyer_income_needed': f"Min {cur} {min_income:,}/month for 70% financing",
                },
                'developer': {
                    'development_potential': dev_potential,
                    'permissible_floors': permissible_floors,
                    'estimated_rental_yield': f"{gross_yield:.1f}% gross / {net_yield:.1f}% net annually",
                    'investment_grade_note': grade_label,
                },
            },
            'recommendations': {
                'verdict': verdict,
                'top_3_actions': [
                    f"Get Fard from {reg_authority}",
                    'Verify seller CNIC matches all property documents',
                    third_action,
                ],
                'red_flags': red_flags,
                'green_flags': green_flags,
            },
        }


# ─── Other markets (KI-045) ────────────────────────────────────────────────────

def _audit_country(country: str, currency: str, city: str = '') -> str:
    """The audit's market: the one given, else the market the city is in (a Lahore house priced in AED is still a
    Pakistan audit), else the market whose currency the value is in, else Pakistan."""
    from apps.markets.registry import MARKET_REGISTRY, get_city_map
    code = (country or '').upper()
    if code in MARKET_REGISTRY:
        return code
    key = (city or '').strip().lower()
    if key:
        found = [cc for cc in MARKET_REGISTRY if key in get_city_map(cc)]
        if len(found) == 1:
            return found[0]
    cur = (currency or PK_CURRENCY).upper()
    for code, cfg in MARKET_REGISTRY.items():
        if cfg.currency == cur:
            return code
    return PK_COUNTRY


def _run_market(country, *, city, location, property_type, value, currency, area_sqm, area_marla,
                owner_name, description) -> dict:
    """Audit for AE, GB, US, CA: same report shape as Pakistan, market rules from ``apps.audit.markets``.

    Benchmarks come only from admin rows for the market (no built-in figures); the market comparison
    otherwise uses live comparable asking prices. Taxes come from the market calculators.
    """
    from apps.markets.engine import FinancialEngine
    from apps.markets.registry import MARKET_REGISTRY

    from . import markets as M
    cfg, prof = MARKET_REGISTRY[country], M.PROFILES[country]
    cur = currency or cfg.currency
    if area_sqm is None and area_marla:
        area_sqm = float(area_marla) * M.SQM_PER_UNIT['marla']
    area_sqm = float(area_sqm) if area_sqm else None
    region = M.region_for(country, city)
    ptype = (property_type or '').lower()

    # ── Market comparison: admin benchmark in this currency, else live comparables ──
    bench = _get_benchmark(city, location, country)
    if bench and (bench.get('currency') or '').upper() != cur:
        bench = None                                   # never compare across currencies
    comparables = _listing_comparables_market(country, cfg, city, property_type, area_sqm, cur, value)
    per_m2 = round(value / area_sqm) if value and area_sqm else None
    basis, low, high = None, None, None
    if bench:
        factor = M.SQM_PER_UNIT.get(bench.get('size_unit') or 'sqm', 1.0)
        low, high = (round(v / factor) for v in bench['ppm'])
        basis = 'benchmark'
    elif comparables.get('available'):
        pm = comparables['price_per_m2']
        low, high = int(pm['p25']['value']), int(pm['p75']['value'])
        basis = 'listing_asking_prices'
    pct_diff, verdict_price = None, 'UNKNOWN'
    if per_m2 and low and high:
        mid = (low + high) / 2
        pct_diff = round((per_m2 - mid) / mid * 100, 1)
        verdict_price = 'ABOVE MARKET' if pct_diff > 15 else 'BELOW MARKET' if pct_diff < -15 else 'FAIR'
    fair_min = int(low * area_sqm) if low and area_sqm else None
    fair_max = int(high * area_sqm) if high and area_sqm else None

    # ── Risk ──
    fraud = M.fraud_check(country, description)
    risk = 2 + (1 if pct_diff is None else 3 if pct_diff > 30 else 2 if pct_diff > 15 else 0)
    risk += min(4, fraud['score'] // 20)
    if 'off-plan' in (description or '').lower() or 'off plan' in (description or '').lower() \
            or 'under construction' in (description or '').lower():
        risk += 1
    risk = max(1, min(10, risk))
    compared = pct_diff is not None
    if risk <= 3 and compared and pct_diff <= 15:
        grade, grade_label = 'A', 'Excellent — fair price and no warning signs found'
    elif risk <= 5:
        grade, grade_label = 'B', 'Good — moderate risk; complete the checks below'
    elif risk <= 7:
        grade, grade_label = 'C', 'Fair — proceed with caution and professional advice'
    else:
        grade, grade_label = 'D', 'Poor — high risk, major red flags detected'
    verdict = ('BUY' if grade == 'A' else 'CONSIDER' if grade == 'B' else 'CAUTION' if grade == 'C' else 'AVOID')
    verdict_reason = {
        'BUY': f'Price in line with the market in {location}, {city} and no warning signs found. Proceed after the standard checks.',
        'CONSIDER': f'Reasonable opportunity in {location}, {city}. Complete every check below before committing.',
        'CAUTION': f'Several risk factors for {location}, {city}. Take legal advice before paying anything.',
        'AVOID': f'High risk profile for this property in {location}, {city}. Resolve the concerns before any payment.',
    }[verdict]
    liq_months = bench.get('liq_months') if bench else None
    liq = (9 if liq_months <= 2 else 7 if liq_months == 3 else 6 if liq_months == 4 else 5 if liq_months == 5 else 4) \
        if liq_months else 5
    if 'commercial' in ptype:
        liq = max(1, liq - 2)

    # ── Costs ──
    kwargs = {'emirate': region} if country == 'AE' else {'province': region or 'ON', 'city': city} \
        if country == 'CA' else {}
    tax = FinancialEngine.calculate_tax(country, value, **kwargs)
    buyer_lines = [{'label': 'Asking price', 'amount': value}]
    if tax.supported and (tax.transfer_tax or tax.stamp_duty):
        label = {'AE': 'Transfer fee and registration', 'GB': 'Stamp Duty Land Tax (standard rate)',
                 'CA': 'Land transfer tax'}.get(country, 'Transfer tax')
        buyer_lines.append({'label': label, 'amount': int(tax.transfer_tax or tax.stamp_duty)})
    elif country == 'CA':
        buyer_lines.append({'label': 'Land transfer tax (not calculated for this province)', 'amount': None})
    buyer_lines += [{'label': lab, 'amount': int(value * pct)} for lab, pct in prof['buyer_pct']]
    buyer_lines += [{'label': lab, 'amount': amt} for lab, amt in prof['buyer_fixed']]
    seller_lines = [{'label': lab, 'amount': int(value * pct)} for lab, pct in prof['seller_pct']]
    seller_lines += [{'label': lab, 'amount': amt} for lab, amt in prof['seller_fixed']]
    buyer_total = sum(x['amount'] or 0 for x in buyer_lines)
    seller_net = value - sum(x['amount'] or 0 for x in seller_lines)
    agent_comm = sum(x['amount'] for x in buyer_lines + seller_lines
                     if 'commission' in x['label'].lower() or 'agent' in x['label'].lower())
    transfer = int(tax.transfer_tax or tax.stamp_duty) if tax.supported else 0
    legal_b = sum(x['amount'] for x in buyer_lines if any(w in x['label'].lower() for w in ('legal', 'conveyanc', 'closing')))
    legal_s = sum(x['amount'] for x in seller_lines if any(w in x['label'].lower() for w in ('legal', 'conveyanc', 'closing')))

    # ── Loan ──
    down = int(value * prof['down_pct'])
    if country == 'CA':
        from apps.markets.calculators.ca import min_down_payment
        down = max(down, min_down_payment(value))
    loan = value - down
    lr = FinancialEngine.check_loan(country, monthly_income=10 ** 9, loan_amount=loan, tenure_years=prof['tenure'])
    emi = lr.monthly_emi if lr.supported else None
    if 'income_multiple' in prof:
        min_income = int(loan / prof['income_multiple'] / 12)
    else:
        min_income = int(emi / prof['income_ratio']) if emi else None

    # ── Yield / growth: only from an admin benchmark ──
    yield_pct = bench.get('yield_pct') if bench else None
    appr = bench.get('appr_pct') if bench else None
    rent = int(value * yield_pct / 100 / 12) if yield_pct else None

    def fv(years):
        if appr is None or not value:
            return None
        v = int(value * (1 + appr / 100) ** years)
        return {'value': v, 'gain': v - value, 'gain_pct': round((v - value) / value * 100, 1)}

    auth = M.authority(country, region)
    legal_items = [{'label': a, 'status': b, 'note': c} for a, b, c in prof['legal']]
    red = list(fraud['flags'][:3])
    green = []
    if verdict_price == 'ABOVE MARKET':
        red.append(f'Price is {pct_diff:.1f}% above the market range — overpaying risk')
    elif verdict_price == 'BELOW MARKET':
        green.append(f'Price is {abs(pct_diff):.1f}% below the market range — check why')
    if verdict_price == 'UNKNOWN':
        red.append('No market comparison available — get an independent valuation')
    if risk >= 7:
        red.append(f'High risk score ({risk}/10) — proceed with extreme caution')
    if grade in ('A', 'B'):
        green.append(f'Investment Grade {grade} — {grade_label}')
    third = (fraud['flags'][0] if fraud['risk'] == 'high'
             else f'Negotiate — the price is {pct_diff:.1f}% above the market range' if verdict_price == 'ABOVE MARKET'
             else 'Get an independent valuation or broker price opinion' if verdict_price == 'UNKNOWN'
             else legal_items[2]['label'] + ': ' + legal_items[2]['note'])
    money = lambda n: f'{cur} {n:,}' if n is not None else 'n/a'   # noqa: E731
    return {
        'market': country,
        'listing_comparables': comparables,
        'provenance': {
            'engine': 'deterministic_market_v1',
            'benchmark_source': 'admin_configured' if bench else 'none',
            'benchmark_match': (bench or {}).get('_provenance', {}).get('match', 'unknown') if bench else 'unknown',
            'comparison_basis': basis,
            'rules_reviewed': M.REVIEWED,
            'value_basis': 'user_provided',
            'is_valuation': False,
            'disclaimer': AUDIT_DISCLAIMER,
        },
        'overview': {
            'city': city, 'location': location, 'property_type': property_type,
            'area_marla': None, 'area_sqm': round(area_sqm, 2) if area_sqm else None,
            'estimated_value': value, 'value_currency': cur, 'estimated_value_pkr': None,
            'owner_name': owner_name, 'price_per_marla': None, 'price_per_m2': per_m2,
        },
        'scores': {
            'risk_score': risk, 'risk_label': 'LOW' if risk <= 3 else 'MEDIUM' if risk <= 6 else 'HIGH',
            'risk_color': 'GREEN' if risk <= 3 else 'YELLOW' if risk <= 6 else 'RED',
            'investment_grade': grade, 'investment_grade_label': grade_label,
            'liquidity_score': liq, 'liquidity_label': ('Unknown' if not liq_months else
                                                        'High' if liq >= 8 else 'Medium' if liq >= 5 else 'Low'),
            'verdict': verdict, 'verdict_reason': verdict_reason,
        },
        'market_analysis': {
            'unit': 'per_m2', 'benchmark_ppm_min': low, 'benchmark_ppm_max': high, 'your_ppm': per_m2,
            'market_avg_ppm': int((low + high) / 2) if low and high else None,
            'price_vs_market': verdict_price, 'price_vs_market_pct': pct_diff, 'area_approved': None,
            'comparable_listings': [], 'estimated_fair_value_min': fair_min, 'estimated_fair_value_max': fair_max,
            'benchmark_currency': cur, 'comparison_basis': basis,
        },
        'financial_analysis': {
            'estimated_value': value, 'value_currency': cur,
            'cost_lines': {'buyer': buyer_lines, 'seller': seller_lines,
                           'tax_notes': [*tax.notes, *prof['tax_notes']] if tax.supported else prof['tax_notes']},
            'true_cost_buyer': {'asking_price': value, 'stamp_duty': transfer, 'registration_fee': 0,
                                'legal_fees': legal_b, 'agent_commission': sum(
                                    x['amount'] for x in buyer_lines if 'commission' in x['label'].lower()),
                                'total': buyer_total},
            'net_in_hand_seller': {'asking_price': value, 'withholding_tax': 0,
                                   'agent_commission': sum(x['amount'] for x in seller_lines
                                                           if 'commission' in x['label'].lower()
                                                           or 'agent' in x['label'].lower()),
                                   'legal_fees': legal_s, 'net': seller_net},
            'tax_table': {'transfer_tax': transfer, 'annual_property_tax': tax.annual_tax or None},
            'rental_analysis': {'estimated_monthly_rent': rent, 'annual_rental_income': rent * 12 if rent else None,
                                'gross_yield_pct': yield_pct, 'rental_tax_pct': None, 'net_yield_pct': None},
            'loan_to_buy': {'min_monthly_income_needed': min_income, 'estimated_emi': emi,
                            'down_payment': down, 'down_payment_pct': round(down / value * 100, 1) if value else None,
                            'annual_rate_pct': lr.annual_rate_pct if lr.supported else None},
            'roi_projections': {'1_year': fv(1), '3_year': fv(3), '5_year': fv(5)},
        },
        'legal_checklist': {'items': legal_items, 'required_documents_buyer': prof['docs_buyer'],
                            'required_documents_seller': prof['docs_seller'], 'registration_authority': auth},
        'fraud_indicators': fraud,
        'role_insights': {
            'buyer': {'summary': f'This {property_type} in {location}, {city} is priced at {money(value)}. '
                                 f'Estimated cost to buy including taxes and fees: {money(buyer_total)}.',
                      'action_items': [f'Verify ownership with {auth} before paying any deposit',
                                       f'Plan for a down payment of about {money(down)}',
                                       *[f'{i["label"]}: {i["note"]}' for i in legal_items[:2]]],
                      'negotiation_tip': ('The price is above the market range — negotiate.' if verdict_price == 'ABOVE MARKET'
                                          else 'The price is below the market range — find out why before acting.'
                                          if verdict_price == 'BELOW MARKET' else
                                          'Compare recent sales before making an offer.')},
            'seller': {'summary': f'Your {property_type} in {location}, {city} at {money(value)} would net about '
                                  f'{money(seller_net)} after typical selling costs.',
                       'optimal_asking_price': (f'{money(fair_max)} (top of the market range)' if fair_max else
                                                'Get a broker price opinion'),
                       'best_time_to_sell': 'When the paperwork listed below is ready',
                       'action_items': [f'Prepare: {", ".join(prof["docs_seller"][:3])}']},
            'agent': {'commission_pkr': None, 'commission': agent_comm,
                      'pitch': f'{property_type} in {location}, {city}. {money(value)}. Grade {grade}. {verdict}.',
                      'deal_readiness': 'HIGH' if risk <= 3 else 'MEDIUM' if risk <= 6 else 'LOW',
                      'buyer_income_needed': (f'Min {money(min_income)}/month to borrow {money(loan)}'
                                              if min_income else 'Ask a mortgage broker')},
            'developer': {'development_potential': 'Check zoning and planning rules with the local authority',
                          'permissible_floors': 'Subject to local zoning / planning permission',
                          'estimated_rental_yield': f'{yield_pct:.1f}% gross' if yield_pct else 'No benchmark yet',
                          'investment_grade_note': grade_label},
        },
        'recommendations': {
            'verdict': verdict,
            'top_3_actions': [f'Verify ownership with {auth}', f'{legal_items[1]["label"]}: {legal_items[1]["note"]}',
                              third],
            'red_flags': red, 'green_flags': green,
        },
    }


def _listing_comparables_market(country, cfg, city, property_type, area_sqm, currency, value) -> dict:
    try:
        from apps.properties import price_context as PC
        from apps.properties.models import Property
        from apps.properties.taxonomy import category_for_property_type
        category = category_for_property_type((property_type or '').lower())
        return PC.context(country=country, city=city, currency=currency, size_m2=area_sqm,
                          category=category if category in Property.Category.values else None,
                          asking_price=value or None, market_name=cfg.name or country)
    except Exception:
        logger.exception('audit: listing comparables failed')
        return {'available': False, 'reason': 'error'}
