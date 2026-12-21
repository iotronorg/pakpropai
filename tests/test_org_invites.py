"""
T-1032c (KI-041) — org invitations: pending until the invitee accepts; notify
via the outbox; accept/decline/revoke/expiry; grant policy re-checked at
acceptance; only the invitee can respond; every step audited.
"""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import AuditLog, OutboxMessage
from apps.organizations.models import OrganizationInvite as Invite, OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_membership, make_user

MEMBERS = '/api/v1/organizations/me/members/'
MY = '/api/v1/organizations/invites/'
ORG_INVITES = '/api/v1/organizations/me/invites/'


def _api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class InviteFlowTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.invitee = make_user(role='agent')

    def _invite(self, role='agent', actor=None):
        r = _api(actor or self.owner).post(MEMBERS, {'phone': self.invitee.phone, 'role': role},
                                           format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def test_pending_grants_nothing_and_notifies(self):
        data = self._invite()
        self.assertEqual(data['status'], 'pending')
        self.assertFalse(M.objects.filter(user=self.invitee, organization=self.org).exists())
        self.assertEqual(OutboxMessage.objects.filter(idempotency_key=f"org_invite:{data['id']}").count(), 1)
        self.assertTrue(AuditLog.objects.filter(detail='membership.invite_created').exists())
        # The invitee sees it; the org's managers see it.
        self.assertEqual([i['id'] for i in _api(self.invitee).get(MY).data], [data['id']])
        self.assertEqual([i['id'] for i in _api(self.owner).get(ORG_INVITES).data], [data['id']])

    def test_accept_creates_membership(self):
        data = self._invite(role='viewer')
        r = _api(self.invitee).post(f"{MY}{data['id']}/accept/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['invite']['status'], 'accepted')
        m = M.objects.get(user=self.invitee, organization=self.org)
        self.assertEqual((m.role, m.is_active), ('viewer', True))
        self.assertTrue(AuditLog.objects.filter(detail='membership.invite_accepted',
                                                actor=self.invitee).exists())
        # A second response is refused.
        self.assertEqual(_api(self.invitee).post(f"{MY}{data['id']}/decline/").status_code, 409)

    def test_decline(self):
        data = self._invite()
        r = _api(self.invitee).post(f"{MY}{data['id']}/decline/")
        self.assertEqual((r.status_code, r.data['invite']['status'], r.data['membership']),
                         (200, 'declined', None))
        self.assertFalse(M.objects.filter(user=self.invitee, organization=self.org).exists())
        self._invite()                                    # can be invited again

    def test_only_invitee_can_respond(self):
        data = self._invite()
        stranger = make_user(role='agent')
        self.assertEqual(_api(stranger).post(f"{MY}{data['id']}/accept/").status_code, 404)
        self.assertEqual(_api(self.owner).post(f"{MY}{data['id']}/accept/").status_code, 404)
        self.assertEqual(_api(stranger).get(MY).data, [])
        self.assertEqual(APIClient().post(f"{MY}{data['id']}/accept/").status_code, 401)

    def test_duplicate_pending_and_existing_member(self):
        self._invite()
        r = _api(self.owner).post(MEMBERS, {'phone': self.invitee.phone, 'role': 'agent'}, format='json')
        self.assertEqual(r.status_code, 409)
        member = make_user(role='agent')
        make_membership(member, self.org, role='agent')
        r = _api(self.owner).post(MEMBERS, {'phone': member.phone, 'role': 'agent'}, format='json')
        self.assertEqual(r.status_code, 409)

    def test_expiry(self):
        data = self._invite()
        Invite.objects.filter(pk=data['id']).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(_api(self.invitee).get(MY).data, [])
        r = _api(self.invitee).post(f"{MY}{data['id']}/accept/")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Invite.objects.get(pk=data['id']).status, 'expired')
        self._invite()                                    # a lapsed invite does not block a new one

    @override_settings(ORG_INVITE_TTL_DAYS=2)
    def test_ttl_setting(self):
        data = self._invite()
        inv = Invite.objects.get(pk=data['id'])
        self.assertAlmostEqual((inv.expires_at - inv.created_at).total_seconds(), 2 * 86400, delta=5)

    def test_revoke(self):
        data = self._invite()
        viewer = make_user(role='agent')
        make_membership(viewer, self.org, role='viewer')
        self.assertEqual(_api(viewer).delete(f"{ORG_INVITES}{data['id']}/").status_code, 403)
        self.assertEqual(_api(self.owner).delete(f"{ORG_INVITES}{data['id']}/").status_code, 204)
        self.assertEqual(_api(self.invitee).post(f"{MY}{data['id']}/accept/").status_code, 409)
        _, other_org = make_developer(org_name='Other')
        self.assertEqual(_api(self.owner).delete(f"{ORG_INVITES}999999/").status_code, 404)

    def test_inviter_losing_rights_voids_invite(self):
        admin = make_user(role='developer')
        admin_m = make_membership(admin, self.org, role='org_admin')
        data = self._invite(actor=admin)
        admin_m.deactivate()                             # inviter left the org
        r = _api(self.invitee).post(f"{MY}{data['id']}/accept/")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Invite.objects.get(pk=data['id']).status, 'revoked')
        self.assertFalse(M.objects.filter(user=self.invitee, organization=self.org, is_active=True).exists())

    def test_grant_policy_still_applies_at_invite_time(self):
        r = _api(self.owner).post(MEMBERS, {'phone': self.invitee.phone, 'role': 'owner'}, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Invite.objects.exists())

    def test_non_manager_cannot_list_org_invites(self):
        viewer = make_user(role='agent')
        make_membership(viewer, self.org, role='viewer')
        self.assertEqual(_api(viewer).get(ORG_INVITES).status_code, 403)


class AgentProfileOnJoinTest(TestCase):
    """UX-AUD-034 (owner 2026-12-17): joining as agent or freelance agent gives an account without an agent
    profile a basic one in the organization, so routing, viewing hours and "My agent profile" work."""

    def setUp(self):
        self.owner, self.org = make_developer()

    def _join(self, user, role='agent', employment_type='internal'):
        r = _api(self.owner).post(MEMBERS, {'phone': user.phone, 'role': role, 'employment_type': employment_type},
                                  format='json')
        self.assertEqual(r.status_code, 201, r.data)
        r = _api(user).post(f"{MY}{r.data['id']}/accept/")
        self.assertEqual(r.status_code, 200, r.data)

    def test_client_account_joining_as_agent_gets_a_profile(self):
        from apps.agents.models import Agent
        client = make_user(role='client', name='Zara Khan')
        self._join(client)
        agent = Agent.objects.get(user=client)
        self.assertEqual((agent.organization_id, agent.employment_type, agent.registration_status, agent.is_active,
                          agent.is_verified, agent.name, agent.phone),
                         (self.org.pk, 'internal', 'approved', True, False, 'Zara Khan', client.phone))
        client.refresh_from_db()
        self.assertEqual(client.role, 'agent')
        m = M.objects.get(user=client, organization=self.org)
        self.assertEqual((m.role, m.employment_type, m.is_active), ('agent', 'internal', True))
        self.assertEqual(_api(client).get('/api/v1/agents/me/').status_code, 200)
        self.assertTrue(AuditLog.objects.filter(detail='membership.agent_profile_created').exists())

    def test_freelance_agent_profile_is_freelance(self):
        from apps.agents.models import Agent
        client = make_user(role='client')
        self._join(client, role='freelance_agent', employment_type='freelance')
        self.assertEqual(Agent.objects.get(user=client).employment_type, 'freelance')
        self.assertEqual(M.objects.get(user=client, organization=self.org).role, 'freelance_agent')

    def test_other_roles_and_existing_profiles_get_none(self):
        from apps.agents.models import Agent
        viewer = make_user(role='client')
        self._join(viewer, role='viewer')
        self.assertFalse(Agent.objects.filter(user=viewer).exists())
        viewer.refresh_from_db()
        self.assertEqual(viewer.role, 'client')
        agent_user, agent = make_agent()
        self._join(agent_user)
        self.assertEqual(list(Agent.objects.filter(user=agent_user)), [agent])

    def test_role_change_to_agent_creates_it_and_keeps_a_developer_account(self):
        from apps.agents.models import Agent
        dev = make_user(role='developer')
        m = make_membership(dev, self.org, role='viewer')
        r = _api(self.owner).patch(f'{MEMBERS}{m.pk}/', {'role': 'agent'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(Agent.objects.filter(user=dev, organization=self.org).exists())
        dev.refresh_from_db()
        self.assertEqual(dev.role, 'developer')

    def test_number_already_on_an_unlinked_profile_is_left_alone(self):
        from apps.agents.models import Agent
        client = make_user(role='client')
        _, orphan = make_agent()
        Agent.objects.filter(pk=orphan.pk).update(user=None, phone=client.phone)
        self._join(client)
        self.assertFalse(Agent.objects.filter(user=client).exists())
        self.assertTrue(M.objects.filter(user=client, organization=self.org, is_active=True).exists())
