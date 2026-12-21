"""
T-5015 (M5 UAE, owner decision 2026-11-30): AE rents are shown per year with the cheque count;
searches default to a yearly budget there; "cheques" finds listings accepting at least N cheques;
the fact check accepts the yearly or monthly figure of the same rent.
"""

from django.test import TestCase

from apps.ai import grounding as G
from apps.properties import criteria as C
from apps.properties import listing_search as S
from apps.properties.models import Property
from tests.factories import make_org, make_property


class AeRentTest(TestCase):
    def setUp(self):
        self.org = make_org(operational_mode='production')

    def ae(self, title, price, price_type='per_year', cheques=None, **kw):
        attrs = {'rent_cheques': cheques} if cheques is not None else {}
        p = make_property(org=self.org, title=title, country='AE', city='Dubai', location='Dubai Marina',
                          currency='AED', purpose='rent_long', price=price, price_type=price_type, **kw)
        Property.objects.filter(pk=p.pk).update(attributes=attrs, is_sandbox=False)
        return Property.objects.get(pk=p.pk)

    def search(self, data):
        crit, assumed = C.prepare(C.parse({'market': 'AE', 'purpose': 'rent_long', **data}))
        return crit, assumed, [h.listing.title for h in S.execute(crit).hits]

    def test_monthly_rent_is_shown_per_year_with_cheques(self):
        p = self.ae('Marina 1BR', 10_000, 'per_month', cheques=4)
        self.assertIn('120,000', S.price_text(p))
        self.assertIn('per year · 4 cheques', S.price_text(p))
        self.assertEqual(S.shown_price(p), (120_000, 'per_year'))
        s = S.summary(p)
        self.assertEqual(s['price_type'], 'per_month')            # the stored fact is unchanged
        self.assertEqual(s['rent_terms']['cheques'], 4)
        one = self.ae('Studio', 50_000, cheques=1)
        self.assertTrue(S.price_text(one).endswith('per year · 1 cheque'))

    def test_other_markets_and_sales_are_unchanged(self):
        pk = make_property(org=self.org, purpose='rent_long', price=80_000, price_type='per_month')
        self.assertTrue(S.price_text(pk).endswith('per month'))
        self.assertIsNone(S.rent_terms(make_property(org=self.org, country='AE', city='Dubai', currency='AED')))

    def test_ae_budget_defaults_to_yearly(self):
        self.ae('Monthly 9k', 9_000, 'per_month')                  # 108k a year
        self.ae('Yearly 150k', 150_000)
        crit, assumed, titles = self.search({'price': {'max': 120_000}})
        self.assertEqual(crit.price.period, 'year')
        self.assertIn('price.period', assumed)
        self.assertEqual(titles, ['Monthly 9k'])

    def test_cheques_filter_finds_listings_accepting_at_least_n(self):
        self.ae('One cheque', 100_000, cheques=1)
        self.ae('Four cheques', 100_000, cheques=4)
        self.ae('Twelve cheques', 100_000, cheques=12)
        self.ae('Unknown', 100_000)
        _, _, titles = self.search({'rent_cheques_min': 4})
        self.assertEqual(sorted(titles), ['Four cheques', 'Twelve cheques'])

    def test_cheques_only_for_rentals(self):
        with self.assertRaises(C.CriteriaInvalid):
            C.prepare(C.parse({'market': 'AE', 'purpose': 'sale', 'rent_cheques_min': 4}))
        with self.assertRaises(C.CriteriaInvalid):
            C.parse({'rent_cheques_min': 13})

    def test_fact_check_accepts_yearly_or_monthly_of_the_same_rent(self):
        p = self.ae('Marina 1BR', 10_000, 'per_month', cheques=4)
        rows = [{'id': str(p.pk), 'source': 'pakprop'}]
        ev = G.Evidence('rent?', [], '')
        ev._listings = G.collect(rows)
        self.assertEqual(G.check('Marina 1BR is AED 120,000 per year.', ev).codes, [])
        self.assertEqual(G.check('Marina 1BR is AED 10,000 per month.', ev).codes, [])
        self.assertIn('price', G.check('Marina 1BR is AED 150,000 per year.', ev).codes)

    def test_tool_argument(self):
        from apps.ai import _tools_listings as T
        args = {k: '' for k in ('market', 'purpose', 'property_type', 'location', 'currency', 'price_period',
                                'size_unit', 'amenities', 'preferred_amenities', 'furnishing', 'completion',
                                'style', 'keywords')}
        args.update({k: 0 for k in ('min_price', 'max_price', 'min_bedrooms', 'max_bedrooms', 'min_bathrooms',
                                    'min_size', 'max_size')}, verified_only=False, min_cheques=4)
        self.assertEqual(T._patch({}, args)['rent_cheques_min'], 4)
        self.assertNotIn('rent_cheques_min', T._patch({}, {**args, 'min_cheques': 20}))
