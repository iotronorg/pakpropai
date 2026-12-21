"""FBG-169 and KI-147 — gap closed in backend session 55 (frontend session 68)."""
import json
from unittest.mock import patch

from django.test import TestCase

from apps.core.models import OutboxMessage
from apps.leads.messaging import listing_card
from apps.leads.models import ConversationMessage as CM
from apps.properties import lifecycle
from apps.properties.models import Property
from apps.properties.tasks import _notify_matching_leads, notify_new_listing, score_property_task
from tests.factories import make_developer, make_lead, make_org, make_property, make_user
from tests.test_fbg_whatsapp import Base, OwnNumber, api

RENT = {'purpose': 'rent_long', 'currency': 'AED', 'price': 120_000}


class ListingCardPriceTest(TestCase):
    def lines(self, **kw):
        return listing_card(make_property(**kw))[0].split('\n')

    def test_sale(self):
        self.assertEqual(self.lines(price=5_000_000, currency='PKR')[1], 'PKR 5,000,000')

    def test_hidden_price_is_never_written(self):
        for kw in ({'price': 987_654}, {'price': None}, {**RENT, 'price': 987_654, 'price_type': 'per_year'}):
            lines = self.lines(**kw, price_on_request=True)
            self.assertEqual(lines[1], 'Price on request')
            self.assertNotIn('987', '\n'.join(lines[:3]))

    def test_rent_has_its_period(self):
        self.assertEqual(self.lines(**RENT, price_type='per_year')[1], 'AED 120,000 per year')
        self.assertEqual(self.lines(**{**RENT, 'currency': 'PKR', 'price': 90_000}, price_type='per_month')[1],
                         'PKR 90,000 per month')

    def test_monthly_rent_in_a_yearly_market_reads_as_on_the_public_page(self):
        prop = make_property(**{**RENT, 'price': 10_000}, price_type='per_month', country='AE')
        self.assertEqual(listing_card(prop)[0].split('\n')[1], 'AED 120,000 per year')

    def test_no_price_no_line(self):
        self.assertEqual(self.lines(price=None)[1], 'DHA Phase 5, Lahore')


class SendListingPriceTest(OwnNumber):
    def test_hidden_price_stays_out_of_the_message_and_the_outbox(self):
        prop = make_property(org=self.org, status='published', price=987_654, price_on_request=True)
        self.inbound()
        r = api(self.owner).post(f'/api/v1/leads/{self.lead.pk}/send-listing/', {'property_id': str(prop.pk)},
                                 format='json')
        self.assertEqual(r.status_code, 201, r.content)
        body = CM.objects.get(pk=r.json()['message_id']).body
        caption = json.loads(OutboxMessage.objects.get(kind='whatsapp.image').payload)['caption']
        for text in (body, caption):
            self.assertIn('Price on request', text)
            self.assertNotIn('987,654', text)


class ListingAlertPriceTest(Base):
    def alert(self, **kw):
        buyer = make_user(role='client')
        make_lead(buyer, self.org, city_interest='Lahore', status='new', intent='buy', budget_max=1_000,
                  budget_currency='PKR')
        prop = make_property(org=self.org, city='Lahore', currency='PKR', **kw)
        sent = _notify_matching_leads(prop)
        rows = OutboxMessage.objects.filter(idempotency_key__startswith=f'listing_alert:{prop.pk}:')
        return sent, [json.loads(r.payload) for r in rows]

    def test_hidden_price_is_not_written_and_does_not_decide_who_is_told(self):
        sent, rows = self.alert(price=987_654, price_on_request=True)
        self.assertEqual(sent, 1)
        self.assertIn('Price on request', json.dumps(rows))
        self.assertNotIn('987,654', json.dumps(rows))

    def test_rent_has_its_period(self):
        _, rows = self.alert(price=900, purpose='rent_long', price_type='per_month')
        self.assertIn('PKR 900 per month', json.dumps(rows))

    def test_budget_still_applies_to_a_public_price(self):
        self.assertEqual(self.alert(price=987_654)[0], 0)


# ── KI-147: the alert goes out on first publication, to the organization's own leads ─────────────

class ListingAlertOnPublishTest(Base):
    URL = '/api/v1/properties/'

    def setUp(self):
        super().setUp()
        self.lead.city_interest, self.lead.status, self.lead.intent = 'Lahore', 'new', 'buy'
        self.lead.save()
        _, other = make_developer(org=make_org(name='Rival'))
        make_lead(make_user(role='client'), other, city_interest='Lahore', status='new', intent='buy')

    def prop(self, **kw):
        return make_property(org=self.org, owner=self.owner, city='Lahore', **kw)

    def move(self, prop, to, **kw):
        with self.captureOnCommitCallbacks(execute=True):
            lifecycle.transition(prop, to, actor=self.owner, **kw)

    def keys(self, prop):
        return list(OutboxMessage.objects.filter(idempotency_key__startswith=f'listing_alert:{prop.pk}:')
                    .values_list('idempotency_key', flat=True))

    def mine(self, prop):
        return [f'listing_alert:{prop.pk}:{self.lead.pk}']

    def create(self, status):
        with self.captureOnCommitCallbacks(execute=True):
            r = api(self.owner, self.org).post(self.URL, {
                'title': 'House', 'city': 'Lahore', 'location': 'DHA', 'category': 'residential', 'purpose': 'sale',
                'price': 100, 'size_value': 5, 'size_unit': 'marla', 'status': status}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        prop = Property.objects.get(pk=r.json()['id'])
        self.assertEqual((prop.status, prop.organization_id), (status, self.org.pk))
        return prop

    def test_draft_is_silent_until_published(self):
        prop = self.create('draft')
        self.assertEqual(self.keys(prop), [])
        self.move(prop, 'published')
        self.assertEqual(self.keys(prop), self.mine(prop))

    def test_created_published(self):
        prop = self.create('published')
        self.assertEqual(self.keys(prop), self.mine(prop))

    def test_publishing_again_is_not_new(self):
        prop = self.prop(status='draft')
        self.move(prop, 'published')
        OutboxMessage.objects.all().delete()                 # as after the outbox purge
        self.move(prop, 'draft')
        self.move(prop, 'published')
        self.assertEqual(self.keys(prop), [])

    def test_taken_down_before_the_task_runs(self):
        prop = self.prop(status='draft')
        self.assertEqual(notify_new_listing(str(prop.pk)), 0)

    def test_system_publication_and_other_moves_are_silent(self):
        prop = self.prop(status='draft')
        self.move(prop, 'published', system=True)
        self.move(prop, 'under_offer')
        self.assertEqual(self.keys(prop), [])

    def test_listing_without_an_organization_alerts_nobody(self):
        prop = make_property(owner=make_user(role='client'), city='Lahore', status='published')
        self.assertEqual(notify_new_listing(str(prop.pk)), 0)

    def test_scoring_does_not_alert(self):
        prop = self.prop(status='published')
        with patch('apps.ai.scoring.score_property', side_effect=RuntimeError):
            score_property_task.apply(args=[str(prop.pk)])
        self.assertEqual(self.keys(prop), [])

    def test_broker_outage_does_not_fail_the_publish(self):
        prop = self.prop(status='draft')
        with patch('apps.properties.tasks.notify_new_listing.delay', side_effect=OSError):
            self.move(prop, 'published')
        prop.refresh_from_db()
        self.assertEqual(prop.status, 'published')
