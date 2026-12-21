"""
``agents/freelance-profile/`` — FBG-158 (owner 2026-12-11): FreelanceAgentProfile is retired; the endpoint
reads and sets ``Agent.license_number`` and reports the agent's approval as the status.
"""
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.agents.models import Agent, FreelanceAgentProfile
from tests.factories import make_agent, make_user

URL = '/api/v1/agents/freelance-profile/'


class FreelanceProfileTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user, self.agent = make_agent()
        self.client.force_authenticate(user=self.user)

    def test_read_without_licence(self):
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data['id'], r.data['verification_status'], r.data['license_number']),
                         (self.agent.pk, 'unverified', ''))

    def test_set_licence_on_the_agent(self):
        r = self.client.post(URL, {'license_number': 'RERA-12345'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data['license_number'], r.data['verification_status']), ('RERA-12345', 'pending'))
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.license_number, 'RERA-12345')
        self.assertFalse(FreelanceAgentProfile.objects.exists())       # nothing written to the old table

    def test_status_follows_approval(self):
        Agent.objects.filter(pk=self.agent.pk).update(is_verified=True, verified_at=timezone.now(),
                                                      license_number='X1')
        self.assertEqual(self.client.get(URL).data['verification_status'], 'verified')
        Agent.objects.filter(pk=self.agent.pk).update(registration_status='rejected')
        self.assertEqual(self.client.get(URL).data['verification_status'], 'rejected')

    def test_non_agent_role_returns_403(self):
        self.client.force_authenticate(user=make_user(role='developer'))
        self.assertEqual(self.client.post(URL, {}).status_code, 403)
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_agent_account_without_profile_404(self):
        self.client.force_authenticate(user=make_user(role='agent'))
        self.assertEqual(self.client.get(URL).status_code, 404)

    def test_unauthenticated_returns_401(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.post(URL, {}).status_code, 401)
