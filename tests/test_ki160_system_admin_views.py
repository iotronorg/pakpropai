"""KI-160: property audits, benchmarks and portal connections ask for the platform role (super, ops), not any admin."""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditBenchmark, PropertyAudit
from apps.inventory.models import ExternalPlatformConnection, SyncConflictAlert
from tests.factories import make_developer, make_property, make_user

V1 = '/api/v1'
ROLES = ('super_admin', 'ops_admin', 'ai_admin', 'compliance_admin', 'billing_admin', 'support_admin', None)
SYSTEM = {'super_admin', 'ops_admin'}


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class SystemAdminViewsTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer()
        self.conn = ExternalPlatformConnection.objects.create(org=self.org, platform='zameen', api_key='k')
        self.admins = {r: make_user(role='admin', platform_role=r) for r in ROLES}

    def check(self, method, path, ok, body=None):
        for role, user in self.admins.items():
            with self.subTest(path=path, method=method, role=role):
                r = getattr(api(user), method)(f'{V1}/{path}', body, format='json')
                self.assertEqual(r.status_code, ok if role in SYSTEM else 403, r.content)

    def test_property_audits_and_benchmarks(self):
        self.check('get', 'audit/', 200)
        self.check('get', 'audit/benchmarks/', 200)
        self.check('post', 'audit/benchmarks/', 400, {})                    # allowed roles reach validation
        b = AuditBenchmark.objects.create(city='lahore', location_key='x', price_per_unit_min=1,
                                          price_per_unit_max=2, yield_pct=1, appr_pct=1, liq_months=1)
        self.check('patch', f'audit/benchmarks/{b.pk}/', 200, {})
        for role in set(ROLES) - SYSTEM:
            self.assertEqual(api(self.admins[role]).delete(f'{V1}/audit/benchmarks/{b.pk}/').status_code, 403)
        self.assertTrue(AuditBenchmark.objects.filter(pk=b.pk).exists())

    def test_audit_pdf(self):
        person = make_user(role='client')
        audit = PropertyAudit.objects.create(user=person, phone=person.phone, estimated_value=1)
        self.check('get', f'audit/download/{audit.pk}/', 404)               # allowed; the audit has no PDF
        self.assertEqual(api(person).get(f'{V1}/audit/download/{audit.pk}/').status_code, 404)
        self.assertEqual(api(make_user(role='client')).get(f'{V1}/audit/download/{audit.pk}/').status_code, 403)

    def test_portal_connections(self):
        one = f'inventory/connections/{self.conn.pk}/'
        for path in ('inventory/connections/', one, f'{one}logs/', 'inventory/conflicts/'):
            self.check('get', path, 200)
        self.check('patch', one, 200, {'is_active': True})
        alert = SyncConflictAlert.objects.create(org=self.org, connection=self.conn, external_delta={},
                                                 internal_state={}, property=make_property(org=self.org))
        self.check('patch', f'inventory/conflicts/{alert.pk}/resolve/', 200, {'resolution': 'manual'})

    def test_an_admin_cannot_add_a_connection_without_an_organization(self):
        r = api(self.admins['super_admin']).post(f'{V1}/inventory/connections/', {'platform': 'bayut'}, format='json')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (400, 'inventory.organization_required'))

    def test_the_organization_keeps_its_own(self):
        c = api(self.owner)
        self.assertEqual(c.get(f'{V1}/inventory/connections/').json()['count'], 1)
        self.assertEqual(c.get(f'{V1}/audit/').status_code, 403)
        rival, _ = make_developer(org_name='Rival')
        self.assertEqual(api(rival).get(f'{V1}/inventory/connections/{self.conn.pk}/').status_code, 404)
