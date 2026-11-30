"""KI-101: the legacy /api/v1/properties/ list and detail hide contacts typed into a private seller's text."""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.properties.models import PropertyImage
from tests.factories import make_org, make_property, make_user

PHONE = '+92 300 1234567'
EMAIL = 'seller@example.com'
TEXT = f'Call {PHONE} or mail {EMAIL}'


class LegacyListingRedactionTest(TestCase):
    def setUp(self):
        self.seller = make_user(role='client')
        self.private = make_property(owner=self.seller, title=f'House {PHONE}', description=TEXT)
        PropertyImage.objects.create(property=self.private, image='x.jpg', caption=f'Mail {EMAIL}',
                                     alt_text=f'Ring {PHONE}')
        self.org_listing = make_property(org=make_org(operational_mode='production'), title=f'Tower {PHONE}', description=TEXT)
        self.client = APIClient()

    def _get(self, user, url):
        self.client.force_authenticate(user)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, getattr(r, 'data', None))
        return r.data

    def _detail(self, user, prop):
        return self._get(user, f'/api/v1/properties/{prop.pk}/')

    def test_other_consumer_sees_redacted_detail(self):
        data = self._detail(make_user(role='client'), self.private)
        blob = str([data['title'], data['description'], data['images']])
        self.assertNotIn('1234567', blob)
        self.assertNotIn(EMAIL, blob)
        self.assertIn('[contact hidden]', data['description'])
        self.assertIn('[contact hidden]', data['images'][0]['caption'])
        self.assertIn('[contact hidden]', data['images'][0]['alt_text'])

    def test_other_consumer_sees_redacted_list_title(self):
        data = self._get(make_user(role='client'), '/api/v1/properties/')
        rows = data['results'] if isinstance(data, dict) else data
        (row,) = [r for r in rows if r['id'] == str(self.private.pk)]
        self.assertNotIn('1234567', row['title'])

    def test_owner_and_staff_see_their_text(self):
        for user in (self.seller, make_user(role='admin')):
            data = self._detail(user, self.private)
            self.assertEqual(data['description'], TEXT)
            self.assertIn(EMAIL, data['images'][0]['caption'])

    def test_organization_text_is_kept(self):
        data = self._detail(make_user(role='client'), self.org_listing)
        self.assertEqual(data['description'], TEXT)
        self.assertIn(PHONE, data['title'])
