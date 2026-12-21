"""T-5108 (owner 2026-11-30: 5 markets): CA pack, GB SDLT 2025, review dates (KI-137), local time zones (KI-077)."""
import importlib
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from apps.core import release_checks as rc
from apps.markets.calculators import ca as CA
from apps.markets.calculators.gb import _calc_sdlt
from apps.markets.engine import FinancialEngine
from apps.markets.registry import get_city_map, get_doc_type_labels, get_financing_calculator
from apps.viewings.services import city_timezone, listing_timezone

PACKS = ('pk', 'ae', 'gb', 'us', 'ca')


class CalculatorTest(SimpleTestCase):
    def test_gb_sdlt_from_april_2025(self):
        self.assertEqual(_calc_sdlt(300_000, 'standard'), 5_000)          # 2% of 125k + 5% of 50k
        self.assertEqual(_calc_sdlt(500_000, 'first_time'), 10_000)        # 5% above 300k
        self.assertEqual(_calc_sdlt(510_000, 'first_time'), _calc_sdlt(510_000, 'standard'))
        self.assertEqual(_calc_sdlt(300_000, 'additional'), 5_000 + 15_000)

    def test_ontario_and_toronto(self):
        self.assertEqual(CA.bracket_tax(500_000, CA.ON_LTT), 6_475)
        r = FinancialEngine.calculate_tax('CA', 500_000, province='ON', city='Toronto')
        self.assertEqual(r.transfer_tax, 6_475 * 2)
        first = FinancialEngine.calculate_tax('CA', 500_000, province='ON', city='Toronto', first_time=True)
        self.assertEqual(first.transfer_tax, 6_475 * 2 - 4_000 - 4_475)
        self.assertEqual(CA.bracket_tax(4_000_000, CA.TORONTO_MLTT) - CA.bracket_tax(3_000_000, CA.TORONTO_MLTT), 35_000)
        self.assertTrue(r.raw['sources'] and r.raw['review_by'])

    def test_bc_and_other_provinces(self):
        self.assertEqual(CA.bracket_tax(1_000_000, CA.BC_PTT), 18_000)
        self.assertEqual(CA.bracket_tax(3_500_000, CA.BC_PTT) - CA.bracket_tax(3_000_000, CA.BC_PTT), 25_000)
        self.assertEqual(FinancialEngine.calculate_tax('CA', 700_000, province='BC', first_time=True).transfer_tax,
                         CA.bracket_tax(700_000, CA.BC_PTT) - 8_000)
        qc = FinancialEngine.calculate_tax('CA', 500_000, province='QC')
        self.assertFalse(qc.supported)

    def test_down_payment_and_stress_test(self):
        self.assertEqual(CA.min_down_payment(700_000), 25_000 + 20_000)
        self.assertEqual(CA.min_down_payment(1_500_000), 300_000)
        loan = FinancialEngine.check_loan('CA', 10_000, 400_000, 25)
        self.assertEqual(loan.annual_rate_pct, 6.5)                        # 4.5 + 2 beats the 5.25 floor


class PackTest(TestCase):
    def test_ca_is_wired_everywhere(self):
        self.assertEqual(get_city_map('CA')['toronto'], 'Toronto')
        self.assertIn('title_register', get_doc_type_labels('CA'))
        self.assertIsNotNone(get_financing_calculator('CA'))
        from apps.ai.prompts import market_fragment
        self.assertIn('LAND TRANSFER TAX', market_fragment('CA').text)

    def test_every_pack_has_review_metadata(self):
        import datetime as dt
        for cc in PACKS:
            mod = importlib.import_module(f'apps.markets.{cc}.knowledge')
            with self.subTest(cc):
                dt.date.fromisoformat(mod.REVIEW_BY)
                self.assertTrue(mod.SOURCES)
                self.assertTrue(all(url.startswith('https://') for _, url in mod.SOURCES))
                self.assertNotIn('2024 rates', mod.MARKET_KNOWLEDGE)

    def test_release_check_flags_unreviewed_packs(self):
        from unittest.mock import patch
        codes = {f.code for f in rc.check_settings('production')}
        self.assertFalse({f'content.market_pack.{cc.upper()}' for cc in PACKS} & codes)   # all reviewed (s45)
        with patch('apps.markets.ae.knowledge.REVIEWER', ''):
            codes = {f.code for f in rc.check_settings('production')}
        self.assertIn('content.market_pack.AE', codes)

    def test_reviews_are_labelled_honestly(self):
        for cc in PACKS:
            mod = importlib.import_module(f'apps.markets.{cc}.knowledge')
            with self.subTest(cc):
                self.assertIn('not a legal sign-off', mod.REVIEWER)


class TimezoneTest(TestCase):
    def test_city_and_location_zones(self):
        self.assertEqual(city_timezone('US', 'Los Angeles'), 'America/Los_Angeles')
        self.assertEqual(city_timezone('CA', 'calgary'), 'America/Edmonton')
        self.assertEqual(city_timezone('PK', 'Lahore'), '')
        from tests.factories import make_org, make_property
        org = make_org()
        p = make_property(org=org, country='US', city='Seattle', currency='USD')
        self.assertEqual(listing_timezone(p), ZoneInfo('America/Los_Angeles'))
        p.city = 'Nowhere'
        self.assertEqual(listing_timezone(p).key, 'America/New_York')       # the market's

    def test_location_node_zone_wins_and_is_validated(self):
        from apps.locations.models import Location
        country = Location.objects.filter(market_id='PK', level='country').first()
        if country is None:
            self.skipTest('no seeded locations')
        country.timezone = 'Mars/Base'
        with self.assertRaises(ValidationError):
            country.full_clean()

    def test_seeded_us_ca_cities_carry_zones(self):
        from apps.locations.models import Location
        from tests.factories import make_org, make_property
        la = Location.objects.get(market_id='US', level='city', name='Los Angeles')
        self.assertEqual(la.timezone, 'America/Los_Angeles')
        self.assertTrue(Location.objects.filter(market_id='CA', level='city', name='Calgary',
                                                timezone='America/Edmonton').exists())
        p = make_property(org=make_org(), country='US', city='Somewhere', currency='USD')
        p.location_ref = la
        self.assertEqual(listing_timezone(p).key, 'America/Los_Angeles')    # the node wins over the city text



class ArabicReviewSheetTest(SimpleTestCase):
    def test_sheet_covers_every_arabic_case_and_place(self):
        import csv
        import tempfile
        from io import StringIO

        from django.core.management import call_command
        with tempfile.TemporaryDirectory() as d:
            call_command('arabic_review_sheet', '--out', f'{d}/sheet.csv', stdout=StringIO())
            with open(f'{d}/sheet.csv', encoding='utf-8-sig') as f:
                rows = list(csv.DictReader(f))
        areas = [r['area'] for r in rows]
        self.assertEqual(sum(a.startswith('eval:') for a in areas), 43)
        self.assertIn('دبي مارينا', [r['arabic_text'] for r in rows])
        self.assertTrue(all(r['reviewer_ok (yes/no)'] in ('yes', 'no') for r in rows))      # every row reviewed
        self.assertTrue(all('not a native-speaker' in r['reviewed_by'] for r in rows))
        allow = next(r for r in rows if r['case_id'] == 'ar-allow-01')
        self.assertIn('answer this normally', allow['what_the_system_does'])
        self.assertIn('بزنس باي', [r['arabic_text'] for r in rows])

    def test_blank_without_review_file(self):
        import csv
        import tempfile
        from io import StringIO

        from django.core.management import call_command
        with tempfile.TemporaryDirectory() as d:
            call_command('arabic_review_sheet', '--out', f'{d}/s.csv', '--review', f'{d}/none.json', stdout=StringIO())
            with open(f'{d}/s.csv', encoding='utf-8-sig') as f:
                self.assertTrue(all(r['reviewer_ok (yes/no)'] == '' for r in csv.DictReader(f)))
