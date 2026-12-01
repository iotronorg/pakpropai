"""T-4080 (owner 2026-11-30: OpenStreetMap): POI import, "near" search, nearby facts with attribution."""
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.geo import poi as G
from apps.geo.models import ATTRIBUTION, PointOfInterest
from apps.properties import criteria as C
from apps.properties import listing_search as S
from apps.properties.models import Property
from tests.factories import make_org, make_property

OVERPASS = {'elements': [
    {'type': 'node', 'id': 1, 'lat': 31.5200, 'lon': 74.3500, 'tags': {'amenity': 'school', 'name': 'City School'}},
    {'type': 'way', 'id': 2, 'center': {'lat': 31.6000, 'lon': 74.4500},
     'tags': {'railway': 'station', 'station': 'subway', 'name': 'Metro A'}},
    {'type': 'node', 'id': 3, 'lat': 31.0, 'lon': 74.0, 'tags': {'leisure': 'park'}},          # unnamed park: skipped
    {'type': 'node', 'id': 4, 'tags': {'amenity': 'school'}},                                   # no point: skipped
]}


class ParseTest(SimpleTestCase):
    def test_classify_and_words(self):
        self.assertEqual(G.classify({'railway': 'station'}), ['train_station'])
        self.assertEqual(G.classify({'railway': 'station', 'station': 'subway'}), ['metro'])
        self.assertEqual(G.kind_in('near metro station'), 'metro')
        self.assertEqual(G.kind_in('close to schools'), 'school')
        self.assertEqual(G.kind_in('بالقرب من مدرسه'), 'school')
        self.assertIsNone(G.kind_in('quiet street'))

    def test_query_checks_the_box(self):
        self.assertIn('nwr["amenity"="school"](24.9,54.9,25.4,55.6);', G.overpass_query('24.9,54.9,25.4,55.6'))
        with self.assertRaises(ValueError):
            G.overpass_query('25,55,24,54')


class PoiTest(TestCase):
    def setUp(self):
        self.org = make_org(operational_mode='production')

    def listing(self, title, lat, lng):
        p = make_property(org=self.org, title=title, purpose='sale', latitude=lat, longitude=lng)
        Property.objects.filter(pk=p.pk).update(is_sandbox=False)
        return Property.objects.get(pk=p.pk)

    def search(self, data):
        crit, _ = C.prepare(C.parse({'market': 'PK', 'purpose': 'sale', **data}))
        return crit, sorted(h.listing.title for h in S.execute(crit).hits)

    def test_import_from_file(self):
        import json
        import tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
            json.dump(OVERPASS, f)
        out = StringIO()
        call_command('import_osm_pois', '--market', 'pk', '--file', f.name, stdout=out)
        self.assertIn('2 points stored for PK', out.getvalue())
        call_command('import_osm_pois', '--market', 'pk', '--file', f.name, stdout=StringIO())   # idempotent
        self.assertEqual(PointOfInterest.objects.count(), 2)

    def test_near_filter_and_free_text(self):
        G.store('PK', OVERPASS)
        self.listing('By the school', 31.52, 74.35)
        self.listing('Far away', 31.80, 74.80)
        crit, titles = self.search({'near': [{'kind': 'school'}]})
        self.assertEqual(titles, ['By the school'])
        crit, titles = self.search({'keywords': 'near a school'})          # free text becomes the filter
        self.assertEqual([n.kind for n in crit.near], ['school'])
        self.assertEqual(crit.unsupported_requests, [])
        self.assertEqual(titles, ['By the school'])

    def test_without_data_it_stays_unsupported(self):
        crit, _ = self.search({'keywords': 'near a hospital', 'near': [{'kind': 'airport'}]})
        self.assertEqual(crit.near, [])
        self.assertEqual({u.reason for u in crit.unsupported_requests}, {'no_data'})
        self.assertEqual(len(crit.unsupported_requests), 2)

    def test_nearby_facts_carry_attribution(self):
        G.store('PK', OVERPASS)
        facts = G.nearby(self.listing('By the school', 31.52, 74.35))
        self.assertEqual(facts['items'][0]['kind'], 'school')
        self.assertEqual((facts['attribution'], facts['approximate']), (ATTRIBUTION, True))
        self.assertIsNone(G.nearby(self.listing('Far away', 31.80, 74.80)))

    def test_stale_rows_are_removed(self):
        G.store('PK', OVERPASS, now=timezone.now() - timezone.timedelta(days=40))
        with mock.patch.object(G, 'fetch', return_value={'elements': OVERPASS['elements'][:1]}):
            G.import_areas({'PK': ['31,74,32,75']})
        self.assertEqual(list(PointOfInterest.objects.values_list('kind', flat=True)), ['school'])

    def test_scheduled_weekly(self):
        from django.conf import settings
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE['import-osm-pois']['task'], 'apps.geo.tasks.import_osm_pois')
