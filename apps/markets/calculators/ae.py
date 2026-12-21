from __future__ import annotations
from .base import MarketCalculator, TaxResult, LoanResult


class UAECalculator(MarketCalculator):
    country = 'AE'

    _DLD_RATE = 0.04          # Dubai Land Department transfer fee (Sharjah, Ajman: also 4%)
    _AD_RATE = 0.02           # Abu Dhabi (ADREC / DARI) transfer fee
    _TRUSTEE_FEE_AED = 4_000  # Dubai registration trustee fee at AED 500,000 or more (+5% VAT)
    _TRUSTEE_FEE_LOW_AED = 2_000   # below AED 500,000 (+5% VAT)
    _TITLE_DEED_FEE_AED = 580      # DLD title deed issue fee
    _MORTGAGE_RATE = 0.04     # Indicative UAE bank mortgage rate

    def calculate_tax(self, fmv: int, is_purchase: bool = True, emirate: str = 'dubai', **kwargs) -> TaxResult:
        emirate = (emirate or 'dubai').strip().lower().replace(' ', '_')
        if not is_purchase:
            return TaxResult(country='AE', supported=True, transfer_tax=0, total_on_sale=0,
                             advice='The buyer pays the transfer fee; the seller usually pays the developer NOC fee.',
                             notes=['UAE has no capital gains tax on property sales by individuals.'])
        if emirate == 'abu_dhabi':
            transfer = int(fmv * self._AD_RATE)
            notes = ['Abu Dhabi transfer fee: 2% of the price (registered through DARI).']
        else:
            trustee = self._TRUSTEE_FEE_AED if fmv >= 500_000 else self._TRUSTEE_FEE_LOW_AED
            trustee_vat = int(trustee * 1.05)
            transfer = int(fmv * self._DLD_RATE) + trustee_vat + self._TITLE_DEED_FEE_AED
            notes = [f'DLD transfer fee: 4% of the price; trustee fee AED {trustee:,} + VAT; title deed AED 580.']
            if emirate != 'dubai':
                notes.append('Outside Dubai and Abu Dhabi, confirm the fee with the emirate\'s land department.')
        notes.insert(0, 'UAE has no income tax, capital gains tax, or inheritance tax on property for individuals.')
        return TaxResult(
            country='AE', supported=True,
            transfer_tax=transfer,
            total_on_sale=0,
            advice='Budget the transfer fee at the time of transfer; it is normally paid by the buyer.',
            notes=notes,
            raw={'emirate': emirate},
        )

    def check_loan(self, monthly_income: int, loan_amount: int,
                   tenure_years: int = 25, down_payment_pct: float = 0.20,
                   **kwargs) -> LoanResult:
        tenure_years = max(5, min(25, tenure_years))
        monthly_rate = self._MORTGAGE_RATE / 12
        n = tenure_years * 12
        emi = int(loan_amount * (monthly_rate * (1 + monthly_rate) ** n)
                  / ((1 + monthly_rate) ** n - 1))
        max_emi = int(monthly_income * 0.50)
        max_loan = int(max_emi * ((1 + monthly_rate) ** n - 1)
                       / (monthly_rate * (1 + monthly_rate) ** n))
        eligible = emi <= max_emi
        dep_pct_int = int(down_payment_pct * 100)
        reason = (
            f'Eligible — EMI AED {emi:,}/month over {tenure_years} years at {self._MORTGAGE_RATE:.1%} p.a. (indicative).'
            if eligible
            else f'EMI AED {emi:,}/month exceeds 50% income limit. Max loan: AED {max_loan:,}.'
        )
        return LoanResult(
            country='AE', supported=True,
            eligible=eligible,
            monthly_emi=emi,
            max_affordable_loan=max_loan,
            annual_rate_pct=round(self._MORTGAGE_RATE * 100, 1),
            tenure_years=tenure_years,
            reason=reason,
            next_steps=[
                f'Minimum {dep_pct_int}% down payment (CBUAE: 20% for an expatriate first home up to AED 5M, 30% above; '
                'off-plan 50%; non-residents usually 35–50%).',
                'Lenders: Emirates NBD, ADCB, Dubai Islamic Bank, Mashreq, FAB.',
                'Required: passport, 6 months bank statements, salary certificate/trade licence.',
            ] if eligible else [],
        )
