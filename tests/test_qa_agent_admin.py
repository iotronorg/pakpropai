"""
QA-BE-030: ``agents/`` and ``agents/{id}/`` served an organization's owners and admins with the platform
admin serializer. They read their agents' national and tax ids (KI-145 / ADR-100: the agent and platform
admins only) and could write platform-owned fields: move an agent into another organization (whose leads
then go to them) and set the rating.
"""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.agents.models import Agent
from apps.leads.assignment import org_agents
from tests.factories import make_agent, make_developer, make_org, make_user
from tests.test_runtime import LOCMEM

IDS = ('national_id_number', 'tax_id_number')


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@override_settings(CACHES=LOCMEM)
class OrgAgentRecordTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        _, self.other = make_developer(org=make_org(name='Other'))
        _, self.agent = make_agent(org=self.org)
        Agent.objects.filter(pk=self.agent.pk).update(
            national_id_number='35202-1234567-1', tax_id_number='NTN-555', is_active=True,
            registration_status=Agent.RegistrationStatus.APPROVED)
        self.url = f'/api/v1/agents/{self.agent.pk}/'

    def test_owner_reads_no_identity_numbers(self):
        r = api(self.owner).get(self.url)
        self.assertEqual(r.status_code, 200)
        for field in IDS:
            self.assertNotIn(field, r.data)
        rows = api(self.owner).get('/api/v1/agents/').data['results']
        self.assertEqual([row['id'] for row in rows], [self.agent.pk])
        for field in IDS:
            self.assertNotIn(field, rows[0])

    def test_owner_cannot_move_an_agent_into_another_organization(self):
        r = api(self.owner).patch(self.url, {'organization': str(self.other.pk)}, format='json')
        self.assertEqual(r.status_code, 200)                       # read-only fields are ignored
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.organization_id, self.org.pk)
        self.assertFalse(org_agents(self.other).filter(pk=self.agent.pk).exists())

    def test_owner_cannot_set_platform_fields(self):
        api(self.owner).patch(self.url, {'rating': '5.0', 'national_id_number': 'X', 'employment_type': 'freelance',
                                         'registration_status': 'rejected'}, format='json')
        self.agent.refresh_from_db()
        self.assertEqual(float(self.agent.rating), 0.0)
        self.assertEqual(self.agent.national_id_number, '35202-1234567-1')
        self.assertEqual(self.agent.employment_type, 'internal')
        self.assertEqual(self.agent.registration_status, Agent.RegistrationStatus.APPROVED)

    def test_owner_still_edits_the_team_fields(self):                         # control
        r = api(self.owner).patch(self.url, {'bio': 'Senior agent', 'is_featured': True}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.bio, self.agent.is_featured), ('Senior agent', True))

    def test_platform_ops_admin_keeps_the_full_record(self):                  # control
        ops = make_user(role='admin', platform_role='ops_admin', is_staff=True)
        r = api(ops).get(self.url)
        self.assertEqual(r.data['national_id_number'], '35202-1234567-1')
        r = api(ops).patch(self.url, {'organization': str(self.other.pk)}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.organization_id, self.other.pk)
