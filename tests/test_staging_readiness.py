"""T-5016 (owner 2026-11-30: 5 markets): staging seed, end-to-end public search per market, readiness checks."""
from io import StringIO

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.markets.readiness import MARKETS, market_findings
from apps.properties.models import Property
from tests.test_runtime import LOCMEM


@override_settings(CACHES=LOCMEM, LICENCE_REQUIRED_MARKETS=['AE'])
class StagingTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_every_market_seeds_publishes_and_is_searchable(self):
        out = StringIO()
        call_command('seed_staging', '--market', 'all', stdout=out)
        call_command('seed_staging', '--market', 'all', stdout=StringIO())        # idempotent
        api = APIClient()
        expect = {'PK': 'PKR', 'AE': 'AED', 'GB': 'GBP', 'US': 'USD', 'CA': 'CAD'}
        for code in MARKETS:
            with self.subTest(code):
                self.assertIn(f'{code}: ', out.getvalue())
                r = api.get('/api/v1/public/listings/search/', {'market': code})
                self.assertEqual(r.status_code, 200, r.data)
                rows = r.data['results']
                self.assertTrue(rows, code)
                self.assertEqual({row['listing']['currency'] for row in rows}, {expect[code]})
        self.assertEqual(Property.objects.filter(title__startswith='[Staging]').count(), 11)
        ar = Property.objects.get(title__contains='دبي')
        self.assertEqual((ar.status, ar.attributes['rent_cheques']), ('published', 2))
        r = api.get('/api/v1/public/listings/search/', {'market': 'AE', 'q': 'شقه'})          # folded Arabic search
        self.assertEqual(r.status_code, 200)

    def test_refused_in_production(self):
        with override_settings(ENVIRONMENT='production'), self.assertRaises(CommandError):
            call_command('seed_staging', '--market', 'PK')

    def test_readiness_findings(self):
        call_command('seed_staging', '--market', 'AE', stdout=StringIO())
        found = {f.code: f.level for f in market_findings('AE')}
        self.assertEqual(found['market.AE.places'], 'ok')
        self.assertEqual(found['market.AE.licences'], 'ok')
        self.assertEqual(found['market.AE.arabic'], 'ok')
        self.assertEqual({f.code: f.level for f in market_findings('US')}['market.US.listing_schema'], 'ok')
        self.assertEqual(market_findings('ZZ')[0].level, 'fail')
        out = StringIO()
        try:
            call_command('check_release', '--market', 'all', '--json', stdout=out)
        except CommandError:
            pass                                    # the test settings fail other checks; the output still lists all
        self.assertIn('market.CA.', out.getvalue())
