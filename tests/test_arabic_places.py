"""
T-5012 (M5 UAE track): Arabic place matching — folded match keys, Arabic aliases for the
seeded AE places, aliases of any level in search criteria and in the autocomplete.
"""
import importlib

from django.db import connection
from django.test import TestCase
from rest_framework.test import APIClient

from apps.locations.models import Location
from apps.locations.services import match_location, normalise
from apps.properties.criteria import resolve_place
from tests.factories import make_user

MIG = importlib.import_module('apps.locations.migrations.0004_arabic_place_names')


def _loc(path):
    return Location.objects.get(path=path)


def _rows(r):
    return r.data['results'] if isinstance(r.data, dict) else r.data


class NormaliseTest(TestCase):
    def test_arabic_variants_share_a_key(self):
        self.assertEqual(normalise('مَرْسَى دُبَيّ'), normalise('مرسي دبى'))
        self.assertEqual(normalise('أبوظبي'), normalise('ابوظبي'))
        self.assertEqual(normalise('المرحلة ٥'), 'المرحله 5')
        self.assertEqual(normalise('D.H.A Ph-05, Block #C'), 'dha phase 5 block c')    # unchanged


class SeededAliasesTest(TestCase):
    def test_seeded_ae_places_have_arabic_aliases(self):
        self.assertIn('مرسى دبي', _loc('ae/dubai/dubai/dubai-marina').aliases)
        self.assertIn('Marina', _loc('ae/dubai/dubai/dubai-marina').aliases)          # English kept
        self.assertIn('الشارقة', _loc('ae/sharjah/sharjah').aliases)

    def test_listing_text_in_arabic_matches_the_seeded_places(self):
        marina = _loc('ae/dubai/dubai/dubai-marina')
        self.assertEqual(match_location('AE', 'دبي', 'مرسى دبي'), marina)
        self.assertEqual(match_location('AE', 'دبى', 'مَرْسَى دُبَيّ', create=False), marina)
        self.assertEqual(match_location('AE', 'ابو ظبي', ''), _loc('ae/abu-dhabi/abu-dhabi'))
        self.assertEqual(match_location('AE', 'Dubai', 'دبي مارينا'), marina)

    def test_search_text_resolves_locality_aliases(self):
        node, rest = resolve_place('AE', 'مرسى دبي')
        self.assertEqual((node, rest), (_loc('ae/dubai/dubai/dubai-marina'), ''))
        node, rest = resolve_place('AE', 'JVC')                      # English locality alias too
        self.assertEqual((node, rest), (_loc('ae/dubai/dubai/jumeirah-village-circle'), ''))
        node, rest = resolve_place('AE', 'الشارقه')                  # a single city wins over its region
        self.assertEqual(node, _loc('ae/sharjah/sharjah'))

    def test_migration_is_idempotent_and_reversible(self):
        from django.apps import apps as live
        MIG.forward(live, connection.schema_editor())
        marina = _loc('ae/dubai/dubai/dubai-marina')
        self.assertEqual(marina.aliases.count('مرسى دبي'), 1)
        MIG.backward(live, connection.schema_editor())
        self.assertEqual(_loc('ae/dubai/dubai/dubai-marina').aliases, ['Marina'])
        MIG.forward(live, connection.schema_editor())
        self.assertIn('مرسى دبي', _loc('ae/dubai/dubai/dubai-marina').aliases)

    def test_migration_refolds_arabic_keys_only(self):
        from django.apps import apps as live
        city = _loc('ae/dubai/dubai')
        ar = Location.objects.create(market_id='AE', parent=city, level='locality', name='النهدة')
        Location.objects.filter(pk=ar.pk).update(match_key='stale')
        Location.objects.filter(pk=city.pk).update(match_key='stale-latin')
        MIG.forward(live, connection.schema_editor())
        self.assertEqual(Location.objects.get(pk=ar.pk).match_key, normalise('النهده'))
        self.assertEqual(Location.objects.get(pk=city.pk).match_key, 'stale-latin')


class AutocompleteTest(TestCase):
    def test_arabic_prefix_finds_names_and_aliases(self):
        c = APIClient()
        c.force_authenticate(make_user(role='client'))
        paths = [x['path'] for x in _rows(c.get('/api/v1/locations/?market=AE&q=مرسى'))]
        self.assertEqual(paths, ['ae/dubai/dubai/dubai-marina'])
        paths = [x['path'] for x in _rows(c.get('/api/v1/locations/?market=AE&level=city&q=الشار'))]
        self.assertEqual(paths, ['ae/sharjah/sharjah'])
        paths = [x['path'] for x in _rows(c.get('/api/v1/locations/?market=AE&q=jv'))]
        self.assertEqual(paths, ['ae/dubai/dubai/jumeirah-village-circle'])     # English alias prefix
        paths = [x['path'] for x in _rows(c.get('/api/v1/locations/?market=PK&level=city&q=lah'))]
        self.assertEqual(paths, ['pk/punjab/lahore'])                            # unchanged
