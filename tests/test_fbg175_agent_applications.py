"""FBG-175 (KI-FE-085, owner 2026-12-12): agent applications on the organization's Team page.

``organizations/me/applications/`` (+ ``{id}/approve/``, ``{id}/reject/``) for owners and org admins by
membership in the organization the request names; others get ``applications.forbidden``. One approval and
rejection path with the console (``agents/{id}/approve|reject/``). An unapproved applicant — who has a
membership from registration — is not listed as a member, and a rejection closes that membership.
"""
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.agents.models import Agent
from apps.core.models import AuditLog
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_membership, make_org, make_user

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
BASE = '/api/v1/organizations/me/'


def client_for(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def register(org, phone):
    """The public self-registration naming the organization (as the sign-up page sends it)."""
    r = APIClient().post('/api/v1/agents/register/', {
        'name': f'Applicant {phone[-3:]}', 'phone': phone, 'password': 'longpassword1',
        'agent_type': 'individual', 'organization': str(org.id), 'license_number': 'BRN-1',
    }, format='json')
    assert r.status_code == 201, r.content
    return Agent.objects.select_related('user').get(phone=phone)


def member(user, org):
    return M.objects.filter(user=user, organization=org, is_active=True).first()


@override_settings(CACHES=_LOCMEM)
class OrgApplicationsTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.org_admin = make_user(role='client')
        make_membership(self.org_admin, self.org, role=M.Role.ORG_ADMIN)
        self.applicant = register(self.org, '+923001230001')
        self.admin = client_for(self.org_admin, self.org)

    def code(self, r):
        return r.json()['error_info']['code']

    def member_ids(self, c):
        return {row['user_id'] for row in c.get(f'{BASE}members/').json()}

    # ── list ───────────────────────────────────────────────────────────────
    def test_owner_and_org_admin_by_membership_list_pending_applications_without_identity_numbers(self):
        for c in (self.admin, client_for(self.owner)):
            r = c.get(f'{BASE}applications/')
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual([row['id'] for row in r.json()], [self.applicant.id])
            row = r.json()[0]
            self.assertEqual((row['registration_status'], row['license_number']), ('pending', 'BRN-1'))
            self.assertTrue(row['applied_at'])
            for secret in ('national_id_number', 'tax_id_number'):
                self.assertNotIn(secret, row)

    def test_another_organizations_applicants_are_not_listed(self):
        _, other = make_developer(org_name='Other')
        register(other, '+923001230002')
        self.assertEqual([row['id'] for row in self.admin.get(f'{BASE}applications/').json()], [self.applicant.id])

    def test_an_unapproved_applicant_is_not_listed_as_a_member(self):
        # Registration gives the applicant a membership (the sync), but they aren't on the team yet.
        self.assertIsNotNone(member(self.applicant.user, self.org))
        self.assertNotIn(str(self.applicant.user_id), self.member_ids(self.admin))
        self.assertIn(str(self.org_admin.pk), self.member_ids(self.admin))

    def test_a_working_agent_left_at_the_default_status_stays_a_member_and_is_no_application(self):
        # The seed commands and older data leave working agents (active accounts) at the model's default
        # `pending`: they must stay on the team and must not be offered for approval.
        working_user, working = make_agent(org=self.org)
        self.assertEqual((working.registration_status, working_user.is_active), ('pending', True))
        self.assertIn(str(working_user.pk), self.member_ids(self.admin))
        self.assertEqual([row['id'] for row in self.admin.get(f'{BASE}applications/').json()], [self.applicant.id])
        r = self.admin.post(f'{BASE}applications/{working.id}/approve/')
        self.assertEqual((r.status_code, self.code(r)), (409, 'applications.not_pending'))

    # ── approve ────────────────────────────────────────────────────────────
    def test_org_admin_approves_the_applicant_joins_and_can_sign_in(self):
        r = self.admin.post(f'{BASE}applications/{self.applicant.id}/approve/')
        self.assertEqual(r.status_code, 200, r.content)
        self.applicant.refresh_from_db()
        self.applicant.user.refresh_from_db()
        self.assertEqual(self.applicant.registration_status, 'approved')
        self.assertTrue(self.applicant.is_active and self.applicant.user.is_active)
        self.assertEqual(self.applicant.verified_by, self.org_admin)
        m = member(self.applicant.user, self.org)
        self.assertEqual((r.json()['member_id'], m.role), (str(m.pk), 'agent'))
        self.assertIn(str(self.applicant.user_id), self.member_ids(self.admin))
        self.assertEqual(self.admin.get(f'{BASE}applications/').json(), [])
        self.assertTrue(AuditLog.objects.filter(actor=self.org_admin, action=AuditLog.Action.APPROVE).exists())
        again = self.admin.post(f'{BASE}applications/{self.applicant.id}/approve/')
        self.assertEqual((again.status_code, self.code(again)), (409, 'applications.not_pending'))

    def test_no_free_seat_is_refused_and_nothing_changes(self):
        with patch('apps.billing.ledger.UsageLedger.within_limit', return_value=False):
            r = self.admin.post(f'{BASE}applications/{self.applicant.id}/approve/')
        self.assertEqual(r.status_code, 402, r.content)
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.registration_status, 'pending')

    # ── reject ─────────────────────────────────────────────────────────────
    def test_reject_needs_a_reason_then_closes_the_membership(self):
        r = self.admin.post(f'{BASE}applications/{self.applicant.id}/reject/', {'rejection_reason': '  '}, format='json')
        self.assertEqual((r.status_code, self.code(r)), (400, 'applications.reason_required'))
        r = self.admin.post(f'{BASE}applications/{self.applicant.id}/reject/',
                            {'rejection_reason': 'No licence on file'}, format='json')
        self.assertEqual(r.status_code, 204, r.content)
        self.applicant.refresh_from_db()
        self.applicant.user.refresh_from_db()
        self.assertEqual((self.applicant.registration_status, self.applicant.rejection_reason),
                         ('rejected', 'No licence on file'))
        self.assertFalse(self.applicant.user.is_active)
        self.assertIsNone(member(self.applicant.user, self.org))
        self.assertEqual(self.admin.get(f'{BASE}applications/').json(), [])
        again = self.admin.post(f'{BASE}applications/{self.applicant.id}/approve/')
        self.assertEqual((again.status_code, self.code(again)), (409, 'applications.not_pending'))

    def test_the_console_rejection_also_closes_the_membership(self):
        platform = make_user(role='admin')
        r = client_for(platform).post(f'/api/v1/agents/{self.applicant.id}/reject/',
                                      {'rejection_reason': 'Duplicate'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(member(self.applicant.user, self.org))

    def test_the_console_approval_still_works(self):
        platform = make_user(role='admin')
        r = client_for(platform).post(f'/api/v1/agents/{self.applicant.id}/approve/')
        self.assertEqual(r.status_code, 200, r.content)
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.registration_status, 'approved')
        self.assertIsNotNone(member(self.applicant.user, self.org))

    # ── who may ────────────────────────────────────────────────────────────
    def test_other_roles_are_refused_with_a_code(self):
        manager = make_user(role='client')
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        agent_user, _ = make_agent(org=self.org)
        for user in (manager, agent_user, make_user(role='client')):
            c = client_for(user, self.org)
            for path, body in (('applications/', None), (f'applications/{self.applicant.id}/approve/', None),
                               (f'applications/{self.applicant.id}/reject/', {'rejection_reason': 'x'})):
                r = c.post(f'{BASE}{path}', body, format='json') if path.endswith('/approve/') or body \
                    else c.get(f'{BASE}{path}')
                self.assertEqual((r.status_code, self.code(r)), (403, 'applications.forbidden'), (user.pk, path))
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.registration_status, 'pending')

    def test_another_organizations_admin_cannot_decide_this_application(self):
        other_admin, other = make_developer(org_name='Other')
        c = client_for(other_admin, other)
        r = c.post(f'{BASE}applications/{self.applicant.id}/approve/')
        self.assertEqual((r.status_code, self.code(r)), (404, 'applications.not_found'))
        r = c.post(f'{BASE}applications/{self.applicant.id}/reject/', {'rejection_reason': 'x'}, format='json')
        self.assertEqual((r.status_code, self.code(r)), (404, 'applications.not_found'))
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.registration_status, 'pending')
