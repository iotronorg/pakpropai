"""FBG-126…135 — gaps closed in backend session 50 (frontend sessions 45–51)."""
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditBenchmark, PropertyAudit
from apps.escrow.models import EscrowDeal
from apps.leads.models import Lead
from apps.notifications.models import Notification
from apps.properties.models import Property
from tests.factories import (make_agent, make_deal, make_developer, make_lead, make_membership, make_org,
                             make_property, make_scan, make_user)
from tests.test_runtime import LOCMEM

V1 = '/api/v1'


def api(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


def admin(role=None):
    return make_user(role='admin', platform_role=role, is_staff=True)


# ── FBG-126: CSRF cookie is never throttled ──────────────────────────────────

@override_settings(CACHES=LOCMEM)
class CsrfNotThrottledTest(TestCase):
    def test_many_calls_from_one_address(self):
        cache.clear()
        c = APIClient(enforce_csrf_checks=True)
        codes = {c.get(f'{V1}/auth/csrf/').status_code for _ in range(40)}
        self.assertEqual(codes, {200})
        self.assertIn('csrftoken', c.cookies)


# ── FBG-127: document scans paged, correctable fields present ────────────────

class DocumentScanListTest(TestCase):
    def test_paged_newest_first_with_fields(self):
        dev, org = make_developer()
        prop = make_property(org=org)
        scans = []
        for i in range(3):
            scan, _ = make_scan(prop, dev)
            scan.registration_number, scan.issue_date = f'REG-{i}', '2020-01-0{}'.format(i + 1)
            scan.save()
            scans.append(scan)
        r = api(admin('super_admin')).get(f'{V1}/verification/documents/?page_size=2')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['count'], 3)
        self.assertEqual(len(r.data['results']), 2)
        self.assertIsNotNone(r.data['next'])
        self.assertEqual(r.data['results'][0]['id'], scans[-1].pk)
        self.assertEqual(r.data['results'][0]['registration_number'], 'REG-2')
        self.assertIn('issue_date', r.data['results'][0])

    def test_schema_declares_review_status(self):
        from drf_spectacular.generators import SchemaGenerator
        op = SchemaGenerator().get_schema(public=True)['paths']['/api/v1/verification/documents/']['get']
        self.assertTrue({'review_status', 'page', 'page_size'} <= {p['name'] for p in op['parameters']})


# ── FBG-128: eval runs list names the suites ──────────────────────────────────

class EvalSuitesTest(TestCase):
    def test_available_suites(self):
        from apps.ai.evals import offline
        r = api(admin('ai_admin')).get(f'{V1}/ai/ops/evals/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['available_suites'], list(offline.SUITES))

    def test_schema_typed(self):
        from drf_spectacular.generators import SchemaGenerator
        schema = SchemaGenerator().get_schema(public=True)
        op = schema['paths']['/api/v1/ai/ops/evals/']['get']
        self.assertTrue({'limit', 'offset'} <= {p['name'] for p in op['parameters']})
        comps = schema['components']['schemas']
        self.assertIn('AIOpsEvalFailure', comps)
        self.assertIn('AIOpsEvalRunStartRequest', comps)


# ── FBG-129: observability (collector tests in test_observability) ───────────

class ObservabilityTraceHoursTest(TestCase):
    def test_hours_echoed_and_forwarded(self):
        with patch('apps.observability.views.MetricsCollector.get_percentiles',
                   return_value={'p50_ms': 1.0, 'p95_ms': 2.0, 'p99_ms': 3.0, 'sample_count': 4}) as m:
            r = api(admin('ops_admin')).get(f'{V1}/observability/traces/?hours=6')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['hours'], 6)
        m.assert_called_once_with('whatsapp.webhook', 6)


# ── FBG-130: revenue per currency ─────────────────────────────────────────────

class RevenueByCurrencyTest(TestCase):
    def test_amounts_never_added_across_currencies(self):
        dev, org = make_developer()
        buyer = make_user()
        for amount, cur in ((100, 'PKR'), (300, 'PKR'), (50, 'AED')):
            make_deal(buyer, make_property(org=org), token_amount=amount, currency=cur)
        EscrowDeal.objects.update(status=EscrowDeal.Status.LOCKED)
        r = api(admin('billing_admin')).get(f'{V1}/reports/revenue/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['deals']['by_currency'], {
            'AED': {'total': 50, 'count': 1, 'avg': 50}, 'PKR': {'total': 400, 'count': 2, 'avg': 200}})
        self.assertEqual(r.data['payments']['by_currency'], {})

    def test_generate_request_types_loan_inputs(self):
        from drf_spectacular.generators import SchemaGenerator
        props = SchemaGenerator().get_schema(public=True)['components']['schemas']['ReportGenerateRequestRequest'][
            'properties']
        self.assertTrue({'monthly_income', 'property_value', 'existing_emis'} <= set(props))


# ── FBG-131: admin alerts ──────────────────────────────────────────────────────

@override_settings(CACHES=LOCMEM)
class AdminAlertsTest(TestCase):
    def setUp(self):
        cache.clear()
        self.super = admin('super_admin')
        self.ops = admin('ops_admin')
        self.billing = admin('billing_admin')
        self.compliance = admin('compliance_admin')

    def _rows(self, event):
        return Notification.objects.filter(event=event)

    def test_security_alert_to_super_and_ops_with_target(self):
        from apps.ai.tasks import alert_security_violation
        with patch('apps.notifications.services.get_wa_client'):
            alert_security_violation('+923001112223', '', 'prompt_injection')
        rows = self._rows('security.guardrail_violation')
        self.assertEqual({n.user_id for n in rows}, {self.super.pk, self.ops.pk})
        self.assertTrue(all(n.path == '/admin/system/security' and n.title for n in rows))

    def test_erasure_failure_written_to_compliance(self):
        from apps.notifications.services import notify_platform_admins
        with patch('apps.notifications.services.get_wa_client'):
            notify_platform_admins(('compliance_admin',), title='Erasure failed', message='x',
                                   event='compliance.erasure_failed', path='/admin/compliance/privacy')
        self.assertEqual({n.user_id for n in self._rows('compliance.erasure_failed')},
                         {self.super.pk, self.compliance.pk})

    def test_erasure_task_failure_path_writes_alert(self):
        from apps.compliance.models import DataDeletionRequest
        from apps.compliance.tasks import execute_rtbf_erasure
        req = DataDeletionRequest.objects.create(user=make_user())
        with patch('apps.notifications.services.get_wa_client'), \
                patch('apps.compliance.erasure.RTBFOrchestrator.execute', side_effect=RuntimeError('boom')):
            execute_rtbf_erasure.push_request(retries=execute_rtbf_erasure.max_retries)
            try:
                with self.assertRaises(RuntimeError):
                    execute_rtbf_erasure.run(str(req.pk))
            finally:
                execute_rtbf_erasure.pop_request()
        req.refresh_from_db()
        self.assertEqual(req.status, DataDeletionRequest.Status.FAILED)
        rows = self._rows('compliance.erasure_failed')
        self.assertEqual({n.user_id for n in rows}, {self.super.pk, self.compliance.pk})
        self.assertTrue(all(n.path == '/admin/compliance/privacy' and n.title for n in rows))


# ── FBG-132: market trends by purpose and currency ───────────────────────────

class MarketTrendsTest(TestCase):
    def test_sale_and_rent_not_averaged_together(self):
        dev, org = make_developer()
        make_property(org=org, price=10_000_000, purpose=Property.Purpose.SALE)
        make_property(org=org, price=100_000, purpose=Property.Purpose.RENT_LONG, price_type='per_month')
        r = api(admin('super_admin')).get(f'{V1}/properties/market-trends/')
        self.assertEqual(r.status_code, 200)
        by_purpose = {row['purpose']: row for row in r.data['results']}
        self.assertEqual(by_purpose['sale']['avg_price'], 10_000_000)
        self.assertEqual(by_purpose['rent_long']['avg_price'], 100_000)
        self.assertTrue(all(row['currency'] for row in r.data['results']))
        r = api(admin('super_admin')).get(f'{V1}/properties/market-trends/?purpose=sale')
        self.assertEqual({row['purpose'] for row in r.data['results']}, {'sale'})
        self.assertEqual(api(admin('super_admin')).get(
            f'{V1}/properties/market-trends/?purpose=nope').status_code, 400)


# ── FBG-133: audit PDF behind API auth; benchmark values checked ─────────────

class AuditDownloadTest(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.audit = PropertyAudit.objects.create(user=self.owner, city='Lahore', location='DHA',
                                                  property_type='house', estimated_value=1_000_000)

    def test_api_auth(self):
        r = api(self.owner).get(f'{V1}/audit/download/{self.audit.pk}/')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (404, 'audit.no_pdf'))
        r = api(make_user()).get(f'{V1}/audit/download/{self.audit.pk}/')
        self.assertEqual(r.status_code, 403)
        self.assertIn(api().get(f'{V1}/audit/download/{self.audit.pk}/').status_code, (401, 403))

    def test_file_when_pdf(self):
        # QA-BE-019: answers the file itself (the 302 went to /media/, which production does not serve).
        from django.core.files.base import ContentFile
        self.audit.pdf_file.save('a.pdf', ContentFile(b'%PDF-1.4'), save=True)
        try:
            r = api(admin('super_admin')).get(f'{V1}/audit/download/{self.audit.pk}/')
            self.assertEqual((r.status_code, r.content), (200, b'%PDF-1.4'))
        finally:
            self.audit.pdf_file.delete(save=False)


class BenchmarkValidationTest(TestCase):
    URL = f'{V1}/audit/benchmarks/'
    GOOD = {'city': 'Lahore', 'location_key': 'fbg133-test', 'price_per_unit_min': 100, 'price_per_unit_max': 200,
            'yield_pct': 5, 'appr_pct': 8, 'liq_months': 6}

    def setUp(self):
        self.c = api(admin('super_admin'))

    def test_create_refuses_impossible_values(self):
        before = AuditBenchmark.objects.count()                  # migrations seed benchmarks
        for bad in ({'price_per_unit_min': -1}, {'price_per_unit_min': 300}, {'yield_pct': 150},
                    {'liq_months': -2}, {'size_unit': 'furlong'}):
            r = self.c.post(self.URL, {**self.GOOD, **bad}, format='json')
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(AuditBenchmark.objects.count(), before)
        self.assertEqual(self.c.post(self.URL, self.GOOD, format='json').status_code, 201)

    def test_patch_checks_merged_row(self):
        b = self.c.post(self.URL, self.GOOD, format='json').data
        r = self.c.patch(f"{self.URL}{b['id']}/", {'price_per_unit_max': 50}, format='json')
        self.assertEqual(r.status_code, 400)                # below the stored minimum
        r = self.c.patch(f"{self.URL}{b['id']}/", {'yield_pct': 7.5}, format='json')
        self.assertEqual((r.status_code, r.data['yield_pct']), (200, 7.5))


# ── FBG-135: performance reports ──────────────────────────────────────────────

class PerformanceReportTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.agent_user, self.agent = make_agent(org=self.org, name='Alice', is_active=True)
        now = timezone.now()
        for days in (1, 2, 10):
            lead = make_lead(make_user(), org=self.org, assigned_agent=self.agent)
            Lead.objects.filter(pk=lead.pk).update(created_at=now - timedelta(days=days))

    def test_interval_series(self):
        r = api(self.dev).get(f'{V1}/reports/agent-performance/?interval=week',
                              HTTP_X_ORGANIZATION_ID=str(self.org.pk))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['interval'], 'week')
        self.assertEqual(sum(p['leads_assigned'] for p in r.data['series']), 3)
        self.assertGreaterEqual(len(r.data['series']), 5)                    # 30 days → 5–6 weeks
        self.assertEqual(api(self.dev).get(f'{V1}/reports/agent-performance/?interval=hour').status_code, 400)

    def test_schema_typed(self):
        from drf_spectacular.generators import SchemaGenerator
        comps = SchemaGenerator().get_schema(public=True)['components']['schemas']
        self.assertIn('AgentPerformanceReport', comps)
        self.assertIn('ListingPerformanceReport', comps)

    def test_my_stats_scoped_by_header(self):
        _, other = make_developer(org_name='Other')
        make_membership(self.agent_user, other)
        make_lead(make_user(), org=other, assigned_agent=self.agent)
        c = api(self.agent_user)
        self.assertEqual(c.get(f'{V1}/reports/my-stats/').data['total_leads'], 4)
        r = c.get(f'{V1}/reports/my-stats/', HTTP_X_ORGANIZATION_ID=str(self.org.pk))
        self.assertEqual((r.data['total_leads'], r.data['organization_id']), (3, str(self.org.pk)))

    @override_settings(CACHES=LOCMEM)
    def test_leaderboard_members_and_period(self):
        cache.clear()
        outsider_user, outsider = make_agent(org=None, name='Freelancer', is_active=True)
        type(outsider).objects.filter(pk=outsider.pk).update(organization=self.org)   # legacy link, no membership
        r = api(self.dev).get(f'{V1}/reports/leaderboard/?refresh=1')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['name'] for row in r.data], ['Alice'])
        today = timezone.now().date()
        r = api(self.dev).get(f'{V1}/reports/leaderboard/?from={today - timedelta(days=3)}&to={today}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['name'] for row in r.data], ['Alice'])
        self.assertEqual(api(self.dev).get(f'{V1}/reports/leaderboard/?from=bad').status_code, 400)
