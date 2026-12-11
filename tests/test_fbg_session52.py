"""FBG-157…161 — gaps closed in backend session 52 (frontend sessions 64–65)."""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.agents.models import Agent, FreelanceAgentProfile
from apps.leads.models import Lead
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_lead, make_membership, make_org, make_user

V1 = '/api/v1'


def api(user=None, org=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def admin(role=None):
    return make_user(role='admin', platform_role=role, is_staff=True)


# ── FBG-157: languages and years of experience ───────────────────────────────

class AgentProfileFieldsTest(TestCase):
    def test_read_and_save(self):
        user, agent = make_agent()
        c = api(user)
        r = c.patch(f'{V1}/agents/me/', {'languages': ['EN', 'Urdu', 'ar', 'en'], 'years_experience': 12},
                    format='json')
        self.assertEqual(r.status_code, 200, r.data)
        agent.refresh_from_db()
        self.assertEqual((agent.languages, agent.years_experience), (['en', 'ur', 'ar'], 12))
        r = c.get(f'{V1}/agents/me/')
        self.assertEqual((r.data['languages'], r.data['years_experience']), (['en', 'ur', 'ar'], 12))

    def test_refused_values(self):
        user, _ = make_agent()
        c = api(user)
        r = c.patch(f'{V1}/agents/me/', {'languages': ['Klingon language']}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(c.patch(f'{V1}/agents/me/', {'years_experience': 71}, format='json').status_code, 400)


# ── FBG-158: freelance profile retired (tests in test_freelance_profile) ─────

class FreelanceLicenceCopyTest(TestCase):
    def test_migration_copies_licence_when_agent_has_none(self):
        from importlib import import_module

        from django.apps import apps as global_apps
        mig = import_module('apps.agents.migrations.0017_freelance_licence_to_agent')
        user, agent = make_agent()
        other_user, other = make_agent()
        Agent.objects.filter(pk=other.pk).update(license_number='KEEP')
        FreelanceAgentProfile.objects.create(user=user, license_number=' RERA-1 ')
        FreelanceAgentProfile.objects.create(user=other_user, license_number='RERA-2')
        mig.copy_licences(global_apps, None)
        agent.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((agent.license_number, other.license_number), ('RERA-1', 'KEEP'))


# ── FBG-159: a day the calendar lacks ────────────────────────────────────────

class ImpossibleDayTest(TestCase):
    def setUp(self):
        cache.clear()
        self.dev, self.org = make_developer()

    def test_export_refuses_with_400(self):
        c = api(self.dev, self.org)
        for day in ('2026-02-31', '2026-13-01'):
            r = c.post(f'{V1}/reports/generate/', {'report_type': 'leads_csv', 'created_after': day}, format='json')
            self.assertEqual(r.status_code, 400, day)
            self.assertIn('created_after', r.data['error_info']['fields'])

    def test_lead_list_and_activity_refuse_with_400(self):
        c = api(self.dev, self.org)
        self.assertEqual(c.get(f'{V1}/leads/?created_after=2026-02-31').status_code, 400)
        self.assertEqual(c.get(f'{V1}/leads/activities/?scope=org&before=2026-02-31T10:00:00Z').status_code, 400)

    def test_helpers(self):
        from apps.core.dates import parse_date, parse_datetime
        self.assertIsNone(parse_date('2026-02-31'))
        self.assertIsNone(parse_datetime('2026-02-31T10:00:00'))
        self.assertEqual(str(parse_date('2026-02-28')), '2026-02-28')


# ── FBG-160: agent stats by membership and organization ──────────────────────

class AgentStatsScopeTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.other_dev, self.other = make_developer(org_name='Other')
        self.user, self.agent = make_agent(org=self.org)
        make_membership(self.user, self.other, role=M.Role.FREELANCE_AGENT)
        make_lead(make_user(), self.org, assigned_agent=self.agent)
        make_lead(make_user(), self.other, assigned_agent=self.agent)

    def test_manager_sees_own_organization_only(self):
        manager = make_user(role='developer')
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        r = api(manager, self.org).get(f'{V1}/agents/{self.agent.pk}/stats/')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['total_leads'], r.data['organization_id']), (1, str(self.org.pk)))

    def test_agent_own_in_active_org(self):
        r = api(self.user, self.other).get(f'{V1}/agents/{self.agent.pk}/stats/')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['total_leads'], r.data['organization_id']), (1, str(self.other.pk)))

    def test_outsiders_refused(self):
        stranger_dev, stranger_org = make_developer(org_name='Stranger')
        self.assertEqual(api(stranger_dev, stranger_org).get(f'{V1}/agents/{self.agent.pk}/stats/').status_code, 404)
        crm = make_user(role='developer')
        make_membership(crm, self.org, role=M.Role.CRM_OPERATOR)
        self.assertEqual(api(crm, self.org).get(f'{V1}/agents/{self.agent.pk}/stats/').status_code, 403)

    def test_platform_admin_all_or_one(self):
        c = api(admin('super_admin'))
        self.assertEqual(c.get(f'{V1}/agents/{self.agent.pk}/stats/').data['total_leads'], 2)
        r = c.get(f'{V1}/agents/{self.agent.pk}/stats/?organization={self.other.pk}')
        self.assertEqual(r.data['total_leads'], 1)
        self.assertEqual(c.get(f'{V1}/agents/{self.agent.pk}/stats/?organization=bad').status_code, 400)


# ── FBG-161: duplicates and merge for an organization ────────────────────────

class OrgDuplicatesTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.other_dev, self.other = make_developer(org_name='Other')
        person = make_user()
        self.a = make_lead(person, self.org)
        self.b = make_lead(person, self.org)
        make_lead(person, self.other)                 # same person in another organization
        elsewhere = make_user()
        make_lead(elsewhere, self.other)
        make_lead(elsewhere, self.other)

    def test_list_is_the_active_organization(self):
        r = api(self.dev, self.org).get(f'{V1}/leads/duplicates/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['count'], 1)
        self.assertEqual({row['id'] for row in r.data['results'][0]['leads']}, {str(self.a.pk), str(self.b.pk)})

    def test_merge_roles(self):
        crm = make_user(role='developer')
        make_membership(crm, self.org, role=M.Role.CRM_OPERATOR)
        r = api(crm, self.org).post(f'{V1}/leads/merge/', {'primary_id': str(self.a.pk),
                                                            'secondary_id': str(self.b.pk)}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(Lead.objects.filter(pk=self.b.pk).exists())
        from apps.core.models import AuditEvent
        self.assertTrue(AuditEvent.objects.filter(action='lead.merged').exists())

    def test_other_orgs_lead_is_not_found(self):
        theirs = Lead.objects.filter(organization=self.other).first()
        r = api(self.dev, self.org).post(f'{V1}/leads/merge/', {'primary_id': str(self.a.pk),
                                                                 'secondary_id': str(theirs.pk)}, format='json')
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Lead.objects.filter(pk=theirs.pk).exists())

    def test_sales_manager_and_agent_refused(self):
        for role in (M.Role.SALES_MANAGER, M.Role.AGENT, M.Role.VIEWER):
            user = make_user(role='developer')
            make_membership(user, self.org, role=role)
            self.assertEqual(api(user, self.org).get(f'{V1}/leads/duplicates/').status_code, 403, role)
