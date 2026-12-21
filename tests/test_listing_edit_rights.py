"""
KI-055 / KI-136 (owner decisions 2026-11-30): editing a listing (PUT/PATCH)
follows ``lifecycle.can_manage``: the owner, the listing agent, staff, and an
active owner/org_admin of the organization of an organization listing. Before,
only the owner could edit, so an agent could not edit a draft they created for
their organization (agent-created listings have no owner). Deleting keeps the
owner/admin rule; moderator powers stay with staff.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.moderation import services as M
from apps.organizations.models import OrganizationMembership as OM
from apps.properties.lifecycle import can_manage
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
        for user in (other_user, make_user(role='client')):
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


class OrgAdminRightsTest(TestCase):
    """KI-136: an organization's owners and admins manage all of its listings."""

    def setUp(self):
        self.dev, self.org = make_developer()                       # OWNER membership
        _, agent = make_agent(org=self.org)
        self.prop = make_property(org=self.org, listed_by_agent=agent, status='draft', is_active=False)
        self.admin = make_user(role='agent')
        OM.objects.create(user=self.admin, organization=self.org, role='org_admin')

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_owner_and_org_admin_edit_and_change_status(self):
        for user in (self.dev, self.admin):
            with self.subTest(user=user.pk):
                r = self._client(user).patch(f'{URL}{self.prop.pk}/', {'title': f'By {user.pk}'}, format='json')
                self.assertEqual(r.status_code, 200, r.data)
        r = self._client(self.admin).get(f'{URL}{self.prop.pk}/transitions/')
        self.assertEqual(r.status_code, 200, r.data)

    def test_listing_agent_and_org_admins_change_status(self):
        # UX-J9: POST transitions follows can_manage like GET and edits; it was 403 for all of them.
        agent_user = self.prop.listed_by_agent.user
        for user, to in ((agent_user, 'published'), (self.admin, 'under_offer'), (self.dev, 'published')):
            with self.subTest(user=user.pk, to=to):
                r = self._client(user).post(f'{URL}{self.prop.pk}/transitions/', {'to': to}, format='json')
                self.assertEqual(r.status_code, 200, r.data)
                self.assertEqual(r.data['status'], to)
        manager = make_user(role='agent')
        OM.objects.create(user=manager, organization=self.org, role='team_manager')
        r = self._client(manager).post(f'{URL}{self.prop.pk}/transitions/', {'to': 'sold'}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_other_roles_orgs_and_inactive_memberships_do_not(self):
        manager = make_user(role='agent')
        OM.objects.create(user=manager, organization=self.org, role='team_manager')
        _, other_org = make_developer(org_name='Other')
        outsider = make_user(role='agent')
        OM.objects.create(user=outsider, organization=other_org, role='org_admin')
        gone = make_user(role='agent')
        OM.objects.create(user=gone, organization=self.org, role='org_admin', is_active=False)
        for user in (manager, outsider, gone):
            with self.subTest(user=user.pk):
                self.assertFalse(can_manage(user, self.prop))

    def test_only_organization_listings(self):
        private = make_property(owner=make_user(role='client'))            # a person's own listing
        self.assertFalse(can_manage(self.admin, private))

    def test_org_admin_cannot_delete(self):
        self.assertIn(self._client(self.admin).delete(f'{URL}{self.prop.pk}/').status_code, (403, 404))

    def test_org_admin_who_is_also_a_moderator_cannot_review_their_own_listing(self):
        self.admin.role, self.admin.platform_role = 'admin', 'ops_admin'
        self.admin.save(update_fields=['role', 'platform_role'])
        Property.objects.filter(pk=self.prop.pk).update(status='pending_review')
        self.prop.refresh_from_db()
        item = M.open_item(self.prop, M.R.REVIEW, flags=[])
        with self.assertRaises(M.ModerationError) as cm:
            M.decide(item.pk, self.admin, 'approve', seen=M.digest(self.prop))
        self.assertEqual(cm.exception.code, 'own_listing')
