"""
Canada: land transfer taxes (Ontario + Toronto, British Columbia) and mortgage qualification (T-5108).

Figures as published by the provinces / City of Toronto (see SOURCES); an engineering draft until a
content owner reviews them (KI-137). Other provinces: not calculated, the answer says so.
"""
from __future__ import annotations

from .base import LoanResult, MarketCalculator, TaxResult

RULES_AS_OF = '2024-04-01'          # Toronto MLTT luxury tiers and BC first-time-buyer thresholds
REVIEW_BY = '2027-04-01'
SOURCES = (
    ('Ontario land transfer tax', 'https://www.ontario.ca/document/land-transfer-tax'),
    ('City of Toronto municipal land transfer tax', 'https://www.toronto.ca/services-payments/property-taxes-utilities/municipal-land-transfer-tax-mltt/'),
    ('BC property transfer tax', 'https://www2.gov.bc.ca/gov/content/taxes/property-taxes/property-transfer-tax'),
    ('Minimum down payment (FCAC)', 'https://www.canada.ca/en/financial-consumer-agency/services/mortgages/down-payment.html'),
)

# (upper bound, rate) — marginal brackets on the purchase price.
ON_LTT = [(55_000, 0.005), (250_000, 0.01), (400_000, 0.015), (2_000_000, 0.02), (float('inf'), 0.025)]
TORONTO_MLTT = [(55_000, 0.005), (250_000, 0.01), (400_000, 0.015), (2_000_000, 0.02), (3_000_000, 0.025),
                (4_000_000, 0.035), (5_000_000, 0.045), (10_000_000, 0.055), (20_000_000, 0.065),
                (float('inf'), 0.075)]
BC_PTT = [(200_000, 0.01), (2_000_000, 0.02), (3_000_000, 0.03), (float('inf'), 0.05)]   # 3% + 2% residential
ON_FTB_REFUND, TORONTO_FTB_REBATE = 4_000, 4_475
BC_FTB_FULL, BC_FTB_LIMIT = 500_000, 835_000
STRESS_FLOOR, STRESS_BUFFER = 5.25, 2.0


def bracket_tax(price: int, brackets) -> int:
    tax, prev = 0.0, 0
    for top, rate in brackets:
        if price <= prev:
            break
        tax += (min(price, top) - prev) * rate
        prev = top
    return int(round(tax))


def min_down_payment(price: int) -> int:
    """5% of the first $500k, 10% of the rest up to $1.5M; 20% at $1.5M or more (insured cap since Dec 2024)."""
    if price >= 1_500_000:
        return int(price * 0.20)
    return int(min(price, 500_000) * 0.05 + max(0, price - 500_000) * 0.10)


class CanadaCalculator(MarketCalculator):
    country = 'CA'
    _CONTRACT_RATE = 4.5           # indicative; the answer says so

    def calculate_tax(self, fmv: int, province: str = 'ON', city: str = '', first_time: bool = False,
                      **kwargs) -> TaxResult:
        province, city = (province or 'ON').upper(), (city or '').strip().lower()
        notes, transfer = [], 0
        if province == 'ON':
            ltt = bracket_tax(fmv, ON_LTT)
            refund = min(ltt, ON_FTB_REFUND) if first_time else 0
            transfer = ltt - refund
            notes.append(f'Ontario land transfer tax: ${ltt:,}' + (f' less first-time buyer refund ${refund:,}' if refund else ''))
            if city == 'toronto':
                mltt = bracket_tax(fmv, TORONTO_MLTT)
                rebate = min(mltt, TORONTO_FTB_REBATE) if first_time else 0
                transfer += mltt - rebate
                notes.append(f'Toronto municipal land transfer tax: ${mltt:,}'
                             + (f' less first-time buyer rebate up to ${rebate:,} (conditions apply)' if rebate else ''))
        elif province == 'BC':
            ptt = bracket_tax(fmv, BC_PTT)
            exempt = 0
            if first_time and fmv <= BC_FTB_LIMIT:
                exempt = min(ptt, bracket_tax(min(fmv, BC_FTB_FULL), BC_PTT))
            transfer = ptt - exempt
            notes.append(f'BC property transfer tax: ${ptt:,}' + (f' less first-time buyer exemption ${exempt:,}' if exempt else ''))
        else:
            notes.append(f'Land transfer tax for {province} is not calculated here; ask a local notary or lawyer.')
        notes += [
            'New homes: GST (5%) or HST applies; rebates may reduce it.',
            'Non-Canadians are prohibited from buying most existing residential property (to 1 January 2027; Budget 2026 proposes 2029).',
            'Selling a principal residence is generally exempt from capital gains tax.',
        ]
        return TaxResult(country='CA', supported=province in ('ON', 'BC'), transfer_tax=transfer,
                         advice='Confirm with a real estate lawyer or notary before closing.', notes=notes,
                         raw={'province': province, 'as_of': RULES_AS_OF, 'review_by': REVIEW_BY,
                              'sources': [{'title': t, 'url': u} for t, u in SOURCES]})

    def check_loan(self, monthly_income: int, loan_amount: int, tenure_years: int = 25,
                   contract_rate_pct: float | None = None, **kwargs) -> LoanResult:
        tenure_years = max(5, min(30, tenure_years))
        contract = contract_rate_pct or self._CONTRACT_RATE
        qualifying = max(STRESS_FLOOR, contract + STRESS_BUFFER)          # the federal stress test
        r, n = qualifying / 100 / 12, tenure_years * 12
        payment = int(loan_amount * r * (1 + r) ** n / ((1 + r) ** n - 1))
        cap = int(monthly_income * 0.39)                                  # GDS limit for insured mortgages
        max_loan = int(cap * ((1 + r) ** n - 1) / (r * (1 + r) ** n))
        ok = payment <= cap
        return LoanResult(
            country='CA', supported=True, eligible=ok, monthly_emi=payment, max_affordable_loan=max_loan,
            annual_rate_pct=qualifying, tenure_years=tenure_years,
            reason=(f'Qualifies at the stress-test rate of {qualifying:.2f}% (~${payment:,}/month).' if ok else
                    f'At the stress-test rate of {qualifying:.2f}% the payment ${payment:,} is above 39% of income. '
                    f'Max loan: ${max_loan:,}.'),
            next_steps=['Minimum down payment: 5% of the first $500,000, 10% of the rest; 20% at $1.5M or more.',
                        'Below 20% down the mortgage needs default insurance (CMHC, Sagen or Canada Guaranty).',
                        'Rates are indicative; get a pre-approval from a lender or broker.'] if ok else [],
            raw={'as_of': RULES_AS_OF, 'review_by': REVIEW_BY})
