"""
KI-055 (owner decision 2026-11-30): editing a listing (PUT/PATCH) follows
``lifecycle.can_manage``: the owner, the listing agent and staff. Before, only
the owner could edit, so an agent could not edit a draft they created for their
organization (agent-created listings have no owner). Deleting keeps the
owner/admin rule.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.properties.models import Property
from tests.factories import make_agent, make_developer, make_property, make_user

URL = '/api/v1/properties/'


class ListingEditRightsTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.agent_user, self.agent = make_agent(org=self.org)
        self.prop = make_property(org=self.org, listed_by_agent=self.agent, status='draft', is_active=False)

    def _patch(self, user, **body):
        c = APIClient()
        c.force_authenticate(user)
        return c.patch(f'{URL}{self.prop.pk}/', body or {'title': 'Edited title'}, format='json')

    def test_listing_agent_can_edit_their_draft(self):
        r = self._patch(self.agent_user)
        self.assertEqual(r.status_code, 200, r.data)
        self.prop.refresh_from_db()
        self.assertEqual(self.prop.title, 'Edited title')

    def test_owner_and_staff_can_edit(self):
        owned = make_property(org=self.org, owner=self.dev)
        c = APIClient()
        c.force_authenticate(self.dev)
        self.assertEqual(c.patch(f'{URL}{owned.pk}/', {'title': 'Mine'}, format='json').status_code, 200)
        self.assertEqual(self._patch(make_user(role='admin')).status_code, 200)

    def test_others_cannot_edit(self):
        other_user, _ = make_agent(org=self.org)                    # same org, not the listing agent
        for user in (other_user, make_user(role='client'), self.dev):  # dev: org owner, not listing owner
            with self.subTest(role=user.role):
                self.assertIn(self._patch(user).status_code, (403, 404))
        self.prop.refresh_from_db()
        self.assertEqual(self.prop.title, 'Test Property')

    def test_listing_agent_cannot_delete(self):
        c = APIClient()
        c.force_authenticate(self.agent_user)
        self.assertIn(c.delete(f'{URL}{self.prop.pk}/').status_code, (403, 404))
        self.assertTrue(Property.objects.filter(pk=self.prop.pk).exists())

    def test_owner_field_stays_read_only(self):
        self._patch(self.agent_user, owner=str(self.agent_user.pk), title='x')
        self.prop.refresh_from_db()
        self.assertIsNone(self.prop.owner_id)
