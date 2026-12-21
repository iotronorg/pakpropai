from __future__ import annotations
from .base import MarketCalculator, TaxResult, LoanResult


class PakistanCalculator(MarketCalculator):
    country = 'PK'

    # Reviewed 2026-12-01 (session 45): Finance Act 2026 and Punjab Stamp (Amendment) Ordinance 2026.
    RULES_AS_OF = '2026-07-01'
    STAMP_DUTY = 0.01            # Punjab, urban and rural, from April 2026; other provinces differ
    CONVENTIONAL_RATE = 0.145    # indicative: KIBOR (~11.5–12% mid-2026) + bank spread
    APNA_GHAR_LOAN_MAX = 1_500_000   # Punjab "Apni Chhat Apna Ghar": interest-free, own plot required

    def calculate_tax(self, fmv: int, filer_status: str = 'filer',
                      properties_count: int = 1, is_self_occupied: bool = False,
                      **kwargs) -> TaxResult:
        from apps.markets.pk.tax import PakistanFBRCalculator
        fbr = PakistanFBRCalculator()
        seller = fbr.calculate_withholding_tax(fmv, filer_status, side='seller')
        buyer = fbr.calculate_withholding_tax(fmv, filer_status, side='buyer')
        stamp = int(fmv * self.STAMP_DUTY)
        notes = [
            'Section 7E (deemed income on property) was withdrawn by the Finance Act 2026; '
            'it may still apply to tax years up to 2026.',
            f'Seller advance tax (236C): {seller.effective_rate:.2%} — PKR {seller.wht_amount:,}.',
            f'Buyer advance tax (236K): {buyer.effective_rate:.2%} — PKR {buyer.wht_amount:,}.',
            f'Stamp duty (Punjab {self.STAMP_DUTY:.0%}): PKR {stamp:,}; registration fees and other provinces '
            'differ — confirm at the sub-registrar.',
        ]
        advice = (
            'Becoming an active filer (ATL) cuts advance tax from about 11.5% to 2.75% on a sale. '
            'Register at the FBR IRIS portal (iris.fbr.gov.pk).'
            if filer_status == 'non_filer'
            else 'Advance tax is adjustable against your final tax when declared in your return.'
        )
        return TaxResult(
            country='PK', supported=True,
            annual_tax=0,
            withholding_tax=seller.wht_amount,
            stamp_duty=stamp,
            total_on_sale=seller.wht_amount,
            exempt=False,             # no annual tax, but transaction taxes apply (so they are shown)
            exemption_reason='',
            advice=advice, notes=notes,
            raw={'buyer_withholding': buyer.wht_amount, 'rules_as_of': self.RULES_AS_OF},
        )

    def check_loan(self, monthly_income: int, loan_amount: int,
                   tenure_years: int = 20, existing_emi: int = 0,
                   scheme: str = 'conventional', **kwargs) -> LoanResult:
        tenure_years = max(5, min(25, tenure_years))
        apna_ghar_ok = scheme == 'apna_ghar' and loan_amount <= self.APNA_GHAR_LOAN_MAX
        rate = 0.0 if apna_ghar_ok else self.CONVENTIONAL_RATE
        monthly_rate = rate / 12
        n = tenure_years * 12

        emi = int(loan_amount * (monthly_rate * (1 + monthly_rate) ** n)
                  / ((1 + monthly_rate) ** n - 1)) if monthly_rate > 0 else loan_amount // n
        max_emi = max(0, int(monthly_income * 0.5) - existing_emi)
        max_loan = int(max_emi * ((1 + monthly_rate) ** n - 1)
                       / (monthly_rate * (1 + monthly_rate) ** n)) \
            if monthly_rate > 0 and max_emi > 0 else max_emi * n

        eligible = emi <= max_emi and monthly_income >= 25_000

        if not eligible:
            reason = (
                'Monthly income below PKR 25,000 minimum.'
                if monthly_income < 25_000
                else f'EMI PKR {emi:,}/month exceeds 50% income limit. Max loan: PKR {max_loan:,}.'
            )
            next_steps: list[str] = []
        else:
            reason = f'Eligible — EMI PKR {emi:,}/month over {tenure_years} years.'
            next_steps = (
                ['Punjab "Apni Chhat Apna Ghar": interest-free loan up to PKR 1.5M to build on your own plot '
                 '(1–5 marla urban, 1–10 marla rural); no other property; apply at acag.punjab.gov.pk',
                 'Documents: CNIC, plot ownership proof, NSER registration']
                if apna_ghar_ok
                else ['Compare rates at HBL, UBL, MCB, Bank Alfalah',
                      'Prepare: 6 months bank statements, CNIC, salary slip/NTN',
                      'Banks usually finance up to 70–85% of value; debt burden up to 50% of net income']
            )
        return LoanResult(
            country='PK', supported=True,
            eligible=eligible,
            monthly_emi=emi,
            max_affordable_loan=max_loan,
            annual_rate_pct=round(rate * 100, 1),
            tenure_years=tenure_years,
            reason=reason,
            next_steps=next_steps,
            raw={'scheme': scheme, 'apna_ghar_eligible': apna_ghar_ok},
        )
