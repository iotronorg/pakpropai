"""
QA-BE-031: ``POST external/inventory/`` (organization API key) saved the listing directly and skipped the
listing API's create path: a trial organization passed its 10-listing cap, a listing went live without
review in a market that reviews listings, and a published listing got no publication date or expiry.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.markets.services import invalidate
from apps.organizations.models import Organization
from apps.properties.models import Property
from tests.factories import make_developer, make_property
from tests.test_api_key_security import _make_key
from tests.test_listing_lifecycle import _market

URL = '/api/v1/external/inventory/'
BODY = {'title': 'Pushed', 'city': 'Lahore', 'location': 'DHA', 'price': 1_000_000}


class InventoryPushTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        Organization.objects.filter(pk=self.org.pk).update(plan=Organization.Plan.BASIC)
        self.key, _ = _make_key(self.org, scopes=['inventory:write'])
        self.addCleanup(invalidate, 'PK')

    def push(self, **extra):
        return APIClient().post(URL, {**BODY, **extra}, format='json', HTTP_X_API_KEY=self.key)

    def test_push_creates_an_organization_listing(self):                        # control
        r = self.push()
        self.assertEqual(r.status_code, 201, r.data)
        p = Property.objects.get(pk=r.data['id'])
        self.assertEqual((p.organization_id, p.listing_owner_type, p.status),
                         (self.org.pk, 'organization', 'published'))
        self.assertIsNotNone(p.published_at)

    def test_review_market_holds_the_listing_for_review(self):
        _market(listing_review_required=True)
        r = self.push(status='published')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Property.objects.get(pk=r.data['id']).status, 'pending_review')

    def test_published_listing_gets_its_expiry(self):
        _market(listing_ttl_days=30)
        r = self.push()
        p = Property.objects.get(pk=r.data['id'])
        self.assertIsNotNone(p.expires_at)
        self.assertEqual((p.expires_at - p.published_at).days, 30)

    def test_trial_plan_cap_applies(self):
        Organization.objects.filter(pk=self.org.pk).update(plan=Organization.Plan.TRIAL)
        for i in range(10):
            make_property(org=self.org, title=f'L{i}')
        r = self.push()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Property.objects.filter(organization=self.org).count(), 10)
