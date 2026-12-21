"""
Tests for PakistanFBRCalculator + get_tax_calculator registry.

Rates: Finance Act 2026 (tax year 2027), reviewed 2026-12-01 (session 45, AI specialist review):
  236C seller: filer 2.75%, non-filer 11.5%
  236K buyer:  filer 1.25%, non-filer 10.5% / 14.5% / 18.5% (≤ 50M / ≤ 100M / above)
  CGT: bought from July 2024 → filer 15% flat (non-filer slab, 15% minimum);
       bought July 2022 – June 2024 → holding-period table (15% … 0% after 6 years)
"""

from unittest.mock import patch
from django.test import TestCase

from apps.markets.pk.tax import PakistanFBRCalculator, BaseTaxCalculator
from apps.markets.registry import get_tax_calculator


def _calc():
    return PakistanFBRCalculator()


class WithholdingTest(TestCase):
    def setUp(self):
        p = patch('apps.config.services.SystemConfigService.get', return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_seller_236c(self):
        r = _calc().calculate_withholding_tax(10_000_000, 'filer')
        self.assertEqual(r.wht_amount, 275_000)
        self.assertEqual(r.breakdown['section'], '236C')
        self.assertEqual(_calc().calculate_withholding_tax(10_000_000, 'non_filer').wht_amount, 1_150_000)

    def test_buyer_236k_filer_flat(self):
        for amount in (3_000_000, 70_000_000, 200_000_000):
            r = _calc().calculate_withholding_tax(amount, 'filer', side='buyer')
            self.assertAlmostEqual(r.effective_rate, 0.0125)
            self.assertEqual(r.breakdown['section'], '236K')

    def test_buyer_236k_non_filer_tiers(self):
        rate = lambda a: _calc().calculate_withholding_tax(a, 'non_filer', side='buyer').effective_rate  # noqa: E731
        self.assertAlmostEqual(rate(50_000_000), 0.105)
        self.assertAlmostEqual(rate(80_000_000), 0.145)
        self.assertAlmostEqual(rate(150_000_000), 0.185)


class CGTTest(TestCase):
    def setUp(self):
        p = patch('apps.config.services.SystemConfigService.get', return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def _cgt(self, years, status='filer'):
        return _calc().calculate_capital_gains_tax(5_000_000, 8_000_000, years, status)

    def test_recent_purchase_is_flat_15_for_filers(self):
        for years in (0, 1, 2):
            r = self._cgt(years)
            self.assertEqual(r.cgt_amount, 450_000)
            self.assertEqual(r.breakdown['regime'], 'acquired_on_or_after_2024_07_01')

    def test_recent_purchase_non_filer_shows_minimum(self):
        r = self._cgt(1, 'non_filer')
        self.assertEqual(r.cgt_amount, 450_000)
        self.assertIn('slab', r.breakdown['note'])

    def test_2022_to_2024_holding_table(self):
        self.assertAlmostEqual(self._cgt(3).effective_rate, 0.10)
        self.assertAlmostEqual(self._cgt(4).effective_rate, 0.075)
        self.assertAlmostEqual(self._cgt(6).effective_rate, 0.025)
        self.assertEqual(self._cgt(7).cgt_amount, 0)

    def test_zero_gain(self):
        r = _calc().calculate_capital_gains_tax(8_000_000, 8_000_000, 1, 'filer')
        self.assertEqual(r.cgt_amount, 0)
        self.assertEqual(r.wht_amount, 0)


class RegistryTest(TestCase):
    def test_registry_returns_pk_calculator(self):
        calc = get_tax_calculator('PK')
        self.assertIsInstance(calc, PakistanFBRCalculator)
        self.assertTrue(calc.supported)

    def test_registry_returns_unsupported_for_ae(self):
        calc = get_tax_calculator('AE')
        self.assertIsInstance(calc, BaseTaxCalculator)
        self.assertFalse(calc.supported)


class SystemConfigOverrideTest(TestCase):
    def test_config_overrides_rate(self):
        def mock_get(key):
            return '0.05' if key == 'fbr_236c_filer_rate' else None

        with patch('apps.config.services.SystemConfigService.get', side_effect=mock_get):
            r = _calc().calculate_withholding_tax(2_000_000, 'filer')
        self.assertEqual(r.wht_amount, 100_000)


class PakistanMarketCalculatorTest(TestCase):
    def test_no_annual_7e_and_both_advance_taxes(self):
        from apps.markets.engine import FinancialEngine
        with patch('apps.config.services.SystemConfigService.get', return_value=None):
            r = FinancialEngine.calculate_tax('PK', fmv=30_000_000)
        self.assertEqual(r.annual_tax, 0)
        self.assertEqual(r.withholding_tax, 825_000)          # 2.75% seller
        self.assertEqual(r.stamp_duty, 300_000)               # Punjab 1%
        self.assertEqual(r.raw['buyer_withholding'], 375_000)  # 1.25% buyer
