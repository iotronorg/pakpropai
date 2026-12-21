"""FBG-010 / 011 / 020 / 023 / 038 / 040 — plans, personal orgs, search, exports, sub-roles, billing admin."""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_lead, make_membership, make_org, make_user
from tests.test_runtime import LOCMEM


def api(user=None, org=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=LOCMEM)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))


class PlansTest(Base):
    @override_settings(PLAN_PRICES={'basic': {'PKR': 15000}}, PLAN_LIMITS_OVERRIDES={'basic': {'max_agents': 15}},
                       STRIPE_PRICE_BASIC_AED='price_123')
    def test_catalogue_and_usage_limits(self):
        body = api().get('/api/v1/billing/plans/').json()
        basic = next(p for p in body['results'] if p['code'] == 'basic')
        self.assertEqual(basic['limits']['max_agents'], 15)
        prices = {p['currency']: p for p in basic['prices']}
        self.assertEqual(prices['PKR']['amount'], 15000)
        self.assertEqual((prices['AED']['amount'], prices['AED']['stripe']), (None, True))
        self.assertIsNone(body['current_plan'])
        self.assertEqual(api(self.owner).get('/api/v1/billing/plans/').json()['current_plan'], self.org.plan)
        usage = api(self.owner).get('/api/v1/billing/usage/').json()
        self.assertIn('limits', usage)
        self.assertIn('remaining', usage['usage']['agents'])
        agent_user, _ = make_agent(org=self.org)
        self.assertEqual(api(agent_user, self.org).get('/api/v1/billing/usage/').status_code, 403)


class PersonalOrgTest(Base):
    def test_backfill_and_approval(self):
        from django.core.management import call_command
        from apps.organizations.personal import ensure_personal_org
        solo_user, solo = make_agent(is_active=True)                   # freelance, no org
        call_command('create_personal_orgs')
        m = M.objects.get(user=solo_user, is_active=True)
        self.assertEqual((m.role, m.organization.org_type), ('owner', 'individual'))
        self.assertIsNone(ensure_personal_org(solo))                    # idempotent
        _, member = make_agent(org=self.org, is_active=True)
        self.assertIsNone(ensure_personal_org(member))                  # agency agents need none


class PersonalOrgOnLeavingTest(Base):
    """UX-AUD-004 (owner 2026-12-17): an approved agent is never left without an organization."""

    def _remove(self, user):
        m = M.objects.get(user=user, organization=self.org, is_active=True)
        return api(self.owner, self.org).delete(f'/api/v1/organizations/me/members/{m.pk}/')

    def test_removed_from_only_agency_gets_personal_org(self):
        user, agent = make_agent(org=self.org, is_active=True, registration_status='approved')
        self.assertEqual(self._remove(user).status_code, 204)
        active = M.objects.filter(user=user, is_active=True).select_related('organization')
        self.assertEqual([(m.role, m.organization.org_type) for m in active], [('owner', 'individual')])
        agent.refresh_from_db()
        self.assertEqual((agent.organization_id, agent.employment_type), (None, 'freelance'))

    def test_admin_clearing_organization_gives_personal_org(self):
        user, agent = make_agent(org=self.org, is_active=True, registration_status='approved')
        agent.organization = None
        agent.employment_type = 'freelance'
        agent.save()
        self.assertEqual(M.objects.get(user=user, is_active=True).organization.org_type, 'individual')

    def test_no_personal_org_while_another_membership_is_active(self):
        user, _ = make_agent(org=self.org, is_active=True, registration_status='approved')
        make_membership(user, make_org(name='Second agency'), role=M.Role.AGENT)
        self.assertEqual(self._remove(user).status_code, 204)
        self.assertFalse(M.objects.filter(user=user, is_active=True, organization__org_type='individual').exists())

    def test_unapproved_agent_gets_none(self):
        user, _ = make_agent(org=self.org, is_active=True)              # pending
        self.assertEqual(self._remove(user).status_code, 204)
        self.assertFalse(M.objects.filter(user=user, is_active=True).exists())


class SearchTest(Base):
    def test_scoped_prefix_search(self):
        person = make_user(name='Zainab Ali', phone='+923004445566')
        make_lead(person, self.org)
        make_lead(make_user(name='Zainab Other'), make_org(name='Other'))
        body = api(self.owner).get('/api/v1/search/global/', {'q': 'zain'}).json()
        self.assertEqual([r['title'] for r in body['results']['leads']], ['Zainab Ali'])
        self.assertEqual(len(api(self.owner).get('/api/v1/search/global/', {'q': '92300444'}).json()['results']['leads']), 1)
        self.assertEqual(api(self.owner).get('/api/v1/search/global/', {'q': 'z'}).status_code, 400)
        self.assertEqual(api(make_user()).get('/api/v1/search/global/', {'q': 'zain'}).status_code, 403)


class ExportTest(Base):
    def test_leads_csv_streams_for_admins_only(self):
        make_lead(make_user(name='=HYPERLINK("x")', phone='+923001231234'), self.org)
        r = api(self.owner).post('/api/v1/reports/generate/', {'report_type': 'leads_csv'}, format='json')
        self.assertEqual(r.status_code, 202, r.content)
        d = api(self.owner).get(r.json()['download'])
        self.assertEqual(d.status_code, 200)
        text = b''.join(d.streaming_content).decode()
        self.assertIn('id,name,phone', text)
        self.assertIn("'=HYPERLINK", text)                              # formula neutralised
        self.assertIn('+923001231234', text)
        agent_user, _ = make_agent(org=self.org)
        self.assertEqual(api(agent_user, self.org).post('/api/v1/reports/generate/', {'report_type': 'leads_csv'},
                                                        format='json').status_code, 403)
        from apps.core.models import AuditEvent
        self.assertTrue(AuditEvent.objects.filter(action='organization.data_exported').exists())


class SubRoleTest(Base):
    def test_platform_views_follow_the_matrix(self):
        support = make_user(role='admin', platform_role='support_admin')
        billing = make_user(role='admin', platform_role='billing_admin')
        ops = make_user(role='admin', platform_role='ops_admin')
        legacy = make_user(role='admin')
        self.assertEqual(api(support).get('/api/v1/reports/revenue/').status_code, 403)
        self.assertEqual(api(billing).get('/api/v1/reports/revenue/').status_code, 200)
        self.assertEqual(api(billing).get('/api/v1/audit-log/').status_code, 403)
        self.assertEqual(api(ops).get('/api/v1/audit-log/').status_code, 200)
        self.assertEqual(api(support).get('/api/v1/auth/users/').status_code, 200)
        self.assertEqual(api(billing).get('/api/v1/auth/users/').status_code, 403)
        self.assertEqual(api(legacy).get('/api/v1/audit-log/').status_code, 200)      # no role yet: full


class BillingAdminTest(Base):
    def test_record_and_read_invoices(self):
        billing = make_user(role='admin', platform_role='billing_admin')
        body = {'organization_id': str(self.org.pk), 'plan': 'basic', 'amount': '15000.00', 'currency': 'PKR',
                'reference': 'HBL-001', 'months': 3}
        self.assertEqual(api(make_user(role='admin', platform_role='support_admin')).post(
            '/api/v1/billing/admin/invoices/', body, format='json').status_code, 403)
        r = api(billing).post('/api/v1/billing/admin/invoices/', body, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.org.refresh_from_db()
        self.assertEqual(self.org.plan, 'basic')
        self.assertEqual(api(billing).post('/api/v1/billing/admin/invoices/', body, format='json').status_code, 409)
        inv = r.json()['id']
        self.assertEqual(api(billing).patch(f'/api/v1/billing/admin/invoices/{inv}/', {'amount': '1'},
                                            format='json').status_code, 400)
        self.assertEqual(api(billing).patch(f'/api/v1/billing/admin/invoices/{inv}/', {'note': 'ok'},
                                            format='json').json()['note'], 'ok')
        self.assertEqual(api(billing).get('/api/v1/billing/admin/invoices/').json()['count'], 1)
        state = api(billing).get(f'/api/v1/billing/admin/organizations/{self.org.pk}/').json()
        self.assertEqual((state['plan'], state['subscription']['status']), ('basic', 'active'))
