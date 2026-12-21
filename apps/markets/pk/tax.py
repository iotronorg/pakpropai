from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class FBRTaxResult:
    country: str
    supported: bool
    wht_amount: int = 0
    cgt_amount: int = 0
    effective_rate: float = 0.0
    breakdown: dict = field(default_factory=dict)


class BaseTaxCalculator:
    country = ''
    supported = False

    def calculate_withholding_tax(self, amount: int, filer_status: str = 'filer') -> FBRTaxResult:
        return FBRTaxResult(country=self.country, supported=False)

    def calculate_capital_gains_tax(
        self, purchase_price: int, sale_price: int,
        holding_years: int, filer_status: str = 'filer',
    ) -> FBRTaxResult:
        return FBRTaxResult(country=self.country, supported=False)


class PakistanFBRCalculator(BaseTaxCalculator):
    """
    FBR Pakistan withholding (sections 236C sale, 236K purchase) and capital gains tax.

    Rates: Finance Act 2026 (tax year 2027, from 1 July 2026) — reviewed 2026-12-01 (session 45, AI specialist
    review authorised by the owner; confirm against the FBR rate card). SystemConfig keys override each rate,
    so a budget change needs a config update only:
    fbr_236c_filer_rate, fbr_236c_non_filer_rate, fbr_236k_filer_rate, fbr_236k_non_filer_tier{1,2,3}_rate,
    fbr_cgt_new_filer_rate.
    """
    country = 'PK'
    supported = True
    RULES_AS_OF = '2026-07-01'

    # 236C (seller) — flat
    _236C = {'filer': 0.0275, 'non_filer': 0.115}
    # 236K (buyer): filer flat; non-filer tiers by value (upper bound, rate)
    _236K_FILER = 0.0125
    _236K_NON_FILER = [(50_000_000, 0.105), (100_000_000, 0.145), (float('inf'), 0.185)]

    # CGT. Acquired on/after 1 July 2024: flat 15% for filers; non-filers at normal slab rates (15%–45%,
    # 15% minimum shown). Acquired 1 July 2022 – 30 June 2024: by holding period (years held → rate).
    _CGT_NEW_FILER = 0.15
    _CGT_NEW_NON_FILER_MIN = 0.15
    _CGT_2022 = {1: 0.15, 2: 0.125, 3: 0.10, 4: 0.075, 5: 0.05, 6: 0.025}
    # holding period (years, rounded down) up to which a sale in 2026-27 is of a property bought after June 2024
    NEW_REGIME_MAX_YEARS = 2

    @staticmethod
    def _cfg(key, default):
        try:
            from apps.config.services import SystemConfigService
            v = SystemConfigService.get(key)
            return float(v) if v not in (None, '') else default
        except Exception:
            return default

    def _rate(self, amount: int, filer_status: str, side: str) -> tuple[float, str]:
        filer = filer_status == 'filer'
        if side == 'buyer':
            if filer:
                return self._cfg('fbr_236k_filer_rate', self._236K_FILER), '236K'
            for i, (cap, rate) in enumerate(self._236K_NON_FILER, 1):
                if amount <= cap:
                    return self._cfg(f'fbr_236k_non_filer_tier{i}_rate', rate), '236K'
        key = 'filer' if filer else 'non_filer'
        return self._cfg(f'fbr_236c_{key}_rate', self._236C[key]), '236C'

    def calculate_withholding_tax(self, amount: int, filer_status: str = 'filer',
                                  side: str = 'seller') -> FBRTaxResult:
        """Advance tax at registration: ``side='seller'`` (236C) or ``'buyer'`` (236K)."""
        rate, section = self._rate(amount, filer_status, side)
        return FBRTaxResult(
            country='PK', supported=True,
            wht_amount=int(amount * rate),
            cgt_amount=0,
            effective_rate=rate,
            breakdown={'section': section, 'side': side, 'filer_status': filer_status, 'rate': rate,
                       'amount': amount, 'rules_as_of': self.RULES_AS_OF,
                       'note': 'Adjustable against the final tax liability when declared in the return.'},
        )

    def calculate_capital_gains_tax(
        self, purchase_price: int, sale_price: int,
        holding_years: int, filer_status: str = 'filer',
    ) -> FBRTaxResult:
        gain = max(0, sale_price - purchase_price)
        if gain == 0:
            return FBRTaxResult(country='PK', supported=True,
                                breakdown={'gain': 0, 'holding_years': holding_years})
        held = max(0, int(holding_years))
        if held <= self.NEW_REGIME_MAX_YEARS:
            regime = 'acquired_on_or_after_2024_07_01'
            rate = (self._cfg('fbr_cgt_new_filer_rate', self._CGT_NEW_FILER) if filer_status == 'filer'
                    else self._CGT_NEW_NON_FILER_MIN)
            note = ('Flat 15% for filers.' if filer_status == 'filer' else
                    'Non-filers are taxed at normal slab rates (15%–45%); 15% shown is the minimum.')
        else:
            regime = 'acquired_2022_07_01_to_2024_06_30'
            rate = self._CGT_2022.get(max(1, held), 0.0)
            note = ('Holding-period table for property bought 1 July 2022 – 30 June 2024; 0% after 6 years. '
                    'Property bought earlier follows older schedules (often lower).')
        return FBRTaxResult(
            country='PK', supported=True,
            wht_amount=0,
            cgt_amount=int(gain * rate),
            effective_rate=rate,
            breakdown={'purchase_price': purchase_price, 'sale_price': sale_price, 'gain': gain,
                       'holding_years': holding_years, 'filer_status': filer_status, 'rate': rate,
                       'regime': regime, 'note': note, 'rules_as_of': self.RULES_AS_OF},
        )
