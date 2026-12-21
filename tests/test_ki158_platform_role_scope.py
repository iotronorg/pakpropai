"""KI-158: views shared by the platform and organizations follow the role matrix (§4.3) on the platform side.

They asked for any ``role='admin'`` account, so every platform role, and an admin with none, could read the
whole audit trail, the privacy log, screenings and reports, and erase any person's data.
"""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.compliance.erasure import RTBFOrchestrator
from apps.compliance.models import DataDeletionRequest
from apps.reports.models import Report
from tests.factories import make_developer, make_lead, make_org, make_user

V1 = '/api/v1'
ROLES = ('super_admin', 'ops_admin', 'ai_admin', 'compliance_admin', 'billing_admin', 'support_admin', None)
AUDIT = {'super_admin', 'ops_admin', 'compliance_admin'}
COMPLIANCE = {'super_admin', 'compliance_admin'}
COSTS = {'super_admin', 'ops_admin', 'ai_admin', 'billing_admin'}
REPORTS = {'super_admin', 'ops_admin', 'billing_admin'}


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class PlatformSideTest(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org(name='Prime')
        self.admins = {r: make_user(role='admin', platform_role=r) for r in ROLES}

    def check(self, path, allowed, **params):
        for role, user in self.admins.items():
            with self.subTest(path=path, role=role):
                cache.clear()                                    # report throttles are per user and shared here
                want = 200 if role in allowed else 403
                self.assertEqual(api(user).get(f'{V1}/{path}', params).status_code, want)

    def test_audit_trail(self):
        self.check('audit-events/', AUDIT)

    def test_compliance(self):
        for path in ('privacy-audit/', 'privacy-audit/export/', 'screenings/', 'screenings/export/',
                     'pii-detections/summary/', 'rtbf/'):
            self.check(f'compliance/{path}', COMPLIANCE)

    def test_ai_costs(self):
        self.check('ai/costs/', COSTS)
        self.check('ai/token-usage/', COSTS)
        self.check('ai/token-budget/', COSTS, org=str(self.org.pk))

    def test_reports(self):
        for path in ('leads/', 'agents/', 'properties/', 'deals/', 'monthly/'):
            self.check(f'reports/{path}', REPORTS)
        for path in ('funnel/', 'wa-tokens/', 'leaderboard/'):
            self.check(f'reports/{path}', REPORTS, org=str(self.org.pk))
        for path in ('agent-performance/', 'listing-performance/'):
            self.check(f'reports/{path}', REPORTS, organization=str(self.org.pk))

    def test_another_persons_report(self):
        report = Report.objects.create(user=make_user(role='client'), report_type='market')
        self.check(f'reports/{report.pk}/', REPORTS)
        self.assertEqual(api(report.user).get(f'{V1}/reports/{report.pk}/').status_code, 200)


class ErasureTest(TestCase):
    def setUp(self):
        cache.clear()
        self.person = make_user(role='client')

    def ask(self, user, phone=None):
        with patch('apps.compliance.tasks.execute_rtbf_erasure.delay') as run:
            r = api(user).post(f'{V1}/compliance/rtbf/initiate/', {'phone_e164': phone or self.person.phone},
                               format='json')
        return r, run

    def test_only_super_and_compliance_admins_erase_a_platform_user(self):
        for role in ROLES:
            with self.subTest(role=role):
                DataDeletionRequest.objects.all().delete()
                r, run = self.ask(make_user(role='admin', platform_role=role))
                allowed = role in COMPLIANCE
                self.assertEqual((r.status_code, run.called, DataDeletionRequest.objects.exists()),
                                 (202 if allowed else 403, allowed, allowed))

    def test_the_service_refuses_too(self):
        billing = make_user(role='admin', platform_role='billing_admin')
        with self.assertRaises(ValueError):
            RTBFOrchestrator().initiate(self.person.phone, None, requested_by_user=billing)

    def test_owner_follows_the_requests_their_organization_started(self):
        owner, org = make_developer()
        rival, _ = make_developer(org_name='Rival')
        make_lead(self.person, org=org)
        r, _ = self.ask(owner)
        self.assertEqual(r.status_code, 202)
        url = f"{V1}/compliance/rtbf/{r.data['request_id']}/"
        self.assertEqual(api(owner).get(url).status_code, 200)
        self.assertEqual(api(rival).get(url).status_code, 404)
        self.assertEqual(api(make_user(role='admin', platform_role='support_admin')).get(url).status_code, 403)
        self.assertEqual(api(make_user(role='admin', platform_role='compliance_admin')).get(url).status_code, 200)


class OrganizationSideTest(TestCase):
    """Nothing changes for organizations."""

    def test_owner_still_reads_their_own(self):
        cache.clear()
        owner, _ = make_developer()
        for path in ('audit-events/', 'compliance/privacy-audit/', 'compliance/screenings/', 'ai/costs/',
                     'ai/token-usage/', 'reports/leads/', 'reports/agents/', 'reports/monthly/'):
            with self.subTest(path=path):
                self.assertEqual(api(owner).get(f'{V1}/{path}').status_code, 200)
