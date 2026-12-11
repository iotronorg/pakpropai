"""KI-145 — agents' national and tax ids reach only the agent themself and platform admins;
the platform-wide list of available agents is for platform admins only."""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.agents.models import Agent
from tests.factories import make_agent, make_client, make_developer, make_lead, make_org, make_user
from tests.test_runtime import LOCMEM

CNIC, NTN = '35202-1234567-1', 'NTN-555'
IDS = ('national_id_number', 'tax_id_number')


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def available_agent(org, **kw):
    user, agent = make_agent(org=org, cities=['Lahore'], **kw)
    Agent.objects.filter(pk=agent.pk).update(
        national_id_number=CNIC, tax_id_number=NTN, is_active=True,
        registration_status=Agent.RegistrationStatus.APPROVED,
        availability_status=Agent.AvailabilityStatus.AVAILABLE)
    agent.refresh_from_db()
    return user, agent


def ids_of(rows):
    return {str(r['id']) for r in rows}


@override_settings(CACHES=LOCMEM)
class AvailableAgentsTest(TestCase):
    URL = '/api/v1/agents/available/'

    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.other_owner, self.other = make_developer(org=make_org(name='Other'))
        self.mine_user, self.mine = available_agent(self.org)
        _, self.theirs = available_agent(self.other)

    def rows(self, user):
        r = api(user).get(self.URL)
        self.assertEqual(r.status_code, 200)
        return r.data['results'] if isinstance(r.data, dict) else r.data

    def test_consumer_sees_no_agents(self):
        self.assertEqual(self.rows(make_client()), [])

    def test_freelancer_without_organization_sees_no_agents(self):
        freelancer, _ = make_agent()
        self.assertEqual(self.rows(freelancer), [])

    def test_org_owner_and_org_agent_see_only_their_organization_without_ids(self):
        for user in (self.owner, self.mine_user):
            rows = self.rows(user)
            self.assertEqual(ids_of(rows), {str(self.mine.pk)})
            for field in IDS:
                self.assertNotIn(field, rows[0])

    def test_platform_admin_sees_everyone(self):
        rows = self.rows(make_user(role='admin', is_staff=True))
        self.assertEqual(ids_of(rows), {str(self.mine.pk), str(self.theirs.pk)})


@override_settings(CACHES=LOCMEM)
class IdentityFieldsTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.agent_user, self.agent = available_agent(self.org)

    def test_team_list_leaves_ids_out(self):
        r = api(self.owner).get('/api/v1/agents/team/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data)
        for field in IDS:
            self.assertNotIn(field, r.data[0])

    def test_suggest_agents_leaves_ids_out(self):
        lead = make_lead(make_client(), self.org, city_interest='Lahore')
        r = api(self.owner).get(f'/api/v1/leads/{lead.pk}/suggest-agents/')
        self.assertEqual(r.status_code, 200)
        for row in r.data:
            for field in IDS:
                self.assertNotIn(field, row)

    def test_agent_reads_and_edits_own_ids(self):
        c = api(self.agent_user)
        r = c.get('/api/v1/agents/me/')
        self.assertEqual((r.data['national_id_number'], r.data['tax_id_number']), (CNIC, NTN))
        r = c.patch('/api/v1/agents/me/', {'tax_id_number': 'NTN-777'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.tax_id_number, 'NTN-777')

    def test_platform_admin_still_reads_ids(self):
        admin = make_user(role='admin', is_staff=True)
        r = api(admin).get(f'/api/v1/agents/{self.agent.pk}/')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['national_id_number'], CNIC)
