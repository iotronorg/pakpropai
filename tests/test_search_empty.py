"""
KI-134 (owner decision 2026-11-30): a relevance search with no criteria besides
the market is shown newest first, served by the index ``prop_newest_idx``
(migration 0052) instead of scoring every listing in the market.
"""
from datetime import timedelta

from django.db import connection
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.properties import criteria as C
from apps.properties import listing_search as S
from tests.test_listing_search import Base

# Every leaf of SearchCriteria, with a value that narrows the search, or None when the
# field changes neither the rows nor their relevance. A new criteria field fails
# test_every_field_is_classified until it is added here and handled in S.narrows().
NARROWING = {
    'purpose': 'sale', 'category': 'residential', 'subtypes': ['house'],
    'location.location_ids': [1], 'location.free_text': 'DHA',
    'location.geo': {'type': 'radius', 'lat': 31.5, 'lng': 74.3, 'radius_m': 1000},
    'price.min': 1, 'price.max': 5_000_000, 'bedrooms.min': 2, 'bedrooms.max': 4,
    'bathrooms.min': 1, 'bathrooms.max': 3, 'size.min': 1, 'size.max': 20,
    'amenities_required': ['gym'], 'amenities_preferred': ['gym'], 'accessibility': ['lift'],
    'furnishing': 'furnished', 'completion': 'ready', 'pets_allowed': False, 'installments': True, 'rent_cheques_min': 4,
    'near': [{'kind': 'school'}],
    'verified_only': True, 'listed_within_days': 7, 'keywords': 'corner', 'soft_preferences.style': ['modern'],
}
NEUTRAL = {'market', 'any_purpose', 'price.currency', 'price.period', 'size.unit', 'soft_preferences.notes',
           'unsupported_requests', 'missing_required', 'confidence'}


def _leaves(model, prefix=''):
    out = set()
    for name, f in model.model_fields.items():
        ann = f.annotation
        sub = ann if isinstance(ann, type) and issubclass(ann, C._M) and name != 'geo' else None
        out |= _leaves(sub, f'{prefix}{name}.') if sub else {f'{prefix}{name}'}
    return out


def _set(path, value):
    head, _, leaf = path.rpartition('.')
    return {'market': 'PK', head: {leaf: value}} if head else {'market': 'PK', path: value}


class NarrowsTest(SimpleTestCase):
    def test_every_field_is_classified(self):
        self.assertEqual(_leaves(C.SearchCriteria), set(NARROWING) | NEUTRAL)

    def test_narrowing_fields(self):
        self.assertFalse(S.narrows(C.SearchCriteria(market='PK')))
        for path, value in NARROWING.items():
            with self.subTest(path=path):
                self.assertTrue(S.narrows(C.SearchCriteria.model_validate(_set(path, value))))

    def test_neutral_fields(self):
        for path, value in (('any_purpose', True), ('price.currency', 'PKR'), ('size.unit', 'marla'),
                            ('soft_preferences.notes', 'quiet'), ('confidence', {'purpose': 0.4})):
            with self.subTest(path=path):
                self.assertFalse(S.narrows(C.SearchCriteria.model_validate(_set(path, value))))


class EmptySearchTest(Base):
    def setUp(self):
        super().setUp()
        now = timezone.now()
        # The best-scored listing is the oldest: relevance would rank it first, newest-first last.
        self.make('Old verified', published_at=now - timedelta(days=60), legal_status='verified', ai_score=99)
        self.make('Middle', published_at=now - timedelta(days=5), ai_score=10)
        self.make('Newest', published_at=now - timedelta(hours=1), ai_score=5)

    def test_empty_relevance_search_is_newest_first(self):
        r = self.run_search({})
        self.assertEqual(([h.listing.title for h in r.hits], r.sort), (['Newest', 'Middle', 'Old verified'], 'newest'))

    def test_any_criterion_keeps_relevance(self):
        r = self.run_search({'purpose': 'sale'})
        self.assertEqual((r.hits[0].listing.title, r.sort), ('Old verified', 'relevance'))
        self.assertEqual(self.run_search({}, sort='price_asc').sort, 'price_asc')

    def test_cursor_pages_through_an_empty_search(self):
        first = self.run_search({}, limit=2)
        crit, _ = C.prepare(C.parse({}))
        second = S.execute(crit, limit=2, cursor=first.next_cursor)
        self.assertEqual([h.listing.title for h in first.hits + second.hits], ['Newest', 'Middle', 'Old verified'])

    def test_api_reports_the_sort(self):
        api = APIClient()
        self.assertEqual(api.post('/api/v1/search/', {}, format='json').data['sort'], 'newest')
        self.assertEqual(api.post('/api/v1/search/', {'purpose': 'sale'}, format='json').data['sort'], 'relevance')
        self.assertEqual(api.get('/api/v1/public/listings/search/').data['sort'], 'newest')

    def test_the_query_can_walk_the_index(self):
        """The ORDER BY Django writes is the indexed expression (else Postgres sorts every match)."""
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as q:
            self.run_search({})
        main = next(x['sql'] for x in q.captured_queries
                    if x['sql'].startswith('SELECT "properties"."id"') and x['sql'].endswith('LIMIT 21'))
        with connection.cursor() as cur:
            cur.execute('SET LOCAL enable_seqscan = off')       # three rows: force the planner to show
            cur.execute('SET LOCAL enable_sort = off')          # whether the index can serve the order
            cur.execute('EXPLAIN ' + main)
            plan = '\n'.join(r[0] for r in cur.fetchall())
        self.assertIn('prop_newest_idx', plan)
