"""QA engagement 2026-12-16: background jobs and public endpoints reviews (QA-BE-033 … QA-BE-036)."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.campaigns.models import Campaign, CampaignRecipient
from apps.leads.models import Lead
from tests.factories import make_developer, make_user

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
_EVIL = '<a href="https://evil.example/login">verify here</a>'


class _OpenLimiter:
    def acquire(self, *_):
        return True


# ── QA-BE-033: campaign dispatch under races and duplicate delivery ─────────────

@override_settings(CACHES=_LOCMEM)
class CampaignDispatchRaceTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        due = timezone.now() - timezone.timedelta(minutes=1)
        self.a = Campaign.objects.create(organization=self.org, created_by=self.dev, name='A',
                                         message_template='Hi', status=Campaign.Status.SCHEDULED, scheduled_at=due)
        self.b = Campaign.objects.create(organization=self.org, created_by=self.dev, name='B',
                                         message_template='Hi', status=Campaign.Status.SCHEDULED, scheduled_at=due)

    def test_cancel_between_read_and_write_is_not_overwritten(self):
        """The owner cancels B while the dispatcher is handling A: B stays cancelled and is never queued."""
        queued = []

        def delay(campaign_id):
            queued.append(campaign_id)
            other = self.b if campaign_id == str(self.a.pk) else self.a
            Campaign.objects.filter(pk=other.pk, status=Campaign.Status.SCHEDULED).update(
                status=Campaign.Status.CANCELLED)

        from apps.campaigns import tasks
        with patch.object(tasks.dispatch_campaign_to_recipients, 'delay', side_effect=delay):
            self.assertEqual(tasks.dispatch_scheduled_campaigns(), 1)
        self.assertEqual(len(queued), 1)
        statuses = sorted(Campaign.objects.filter(pk__in=[self.a.pk, self.b.pk]).values_list('status', flat=True))
        self.assertEqual(statuses, [Campaign.Status.CANCELLED, Campaign.Status.SENDING])

    def test_send_now_between_read_and_write_is_not_queued_twice(self):
        queued = []

        def delay(campaign_id):
            queued.append(campaign_id)
            other = self.b if campaign_id == str(self.a.pk) else self.a
            # "send now" on the other campaign: the view moves it to SENDING and queues it itself
            if Campaign.objects.filter(pk=other.pk, status=Campaign.Status.SCHEDULED).update(
                    status=Campaign.Status.SENDING):
                queued.append(str(other.pk))

        from apps.campaigns import tasks
        with patch.object(tasks.dispatch_campaign_to_recipients, 'delay', side_effect=delay):
            tasks.dispatch_scheduled_campaigns()
        self.assertEqual(sorted(queued), sorted({str(self.a.pk), str(self.b.pk)}))   # each once

    def test_cancel_refused_once_the_campaign_is_going_out(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(self.dev)
        Campaign.objects.filter(pk=self.a.pk).update(status=Campaign.Status.SENDING)
        resp = client.post(f'/api/v1/campaigns/{self.a.pk}/cancel/', HTTP_X_ORGANIZATION_ID=str(self.org.pk))
        self.assertEqual(resp.status_code, 400, resp.content)
        self.a.refresh_from_db()
        self.assertEqual(self.a.status, Campaign.Status.SENDING)


@override_settings(CACHES=_LOCMEM)
class CampaignRecipientClaimTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.campaign = Campaign.objects.create(organization=self.org, created_by=self.dev, name='C',
                                                message_template='Hi', status=Campaign.Status.SENDING)
        buyer = make_user(phone='+923001112233')
        lead = Lead.objects.create(user=buyer, organization=self.org, status='warm')
        self.recipient = CampaignRecipient.objects.create(campaign=self.campaign, lead=lead, phone=buyer.phone)

    def test_two_runs_send_one_message(self):
        """Duplicate delivery of the dispatch task: both runs hold the row as PENDING; one message goes out."""
        from apps.campaigns.campaign_manager import CampaignOrchestrator
        wa = MagicMock()
        wa.send_text.return_value = {'messages': [{'id': 'wamid.1'}]}
        first = CampaignRecipient.objects.get(pk=self.recipient.pk)
        second = CampaignRecipient.objects.get(pk=self.recipient.pk)
        CampaignOrchestrator().dispatch_one(first, wa, _OpenLimiter())
        CampaignOrchestrator().dispatch_one(second, wa, _OpenLimiter())
        self.assertEqual(wa.send_text.call_count, 1)
        self.recipient.refresh_from_db()
        self.assertEqual((self.recipient.delivery_status, self.recipient.meta_message_id), ('sent', 'wamid.1'))

    def test_meta_429_leaves_the_row_for_the_retry(self):
        from apps.campaigns.campaign_manager import CampaignOrchestrator, MetaRateLimitError
        wa = MagicMock()
        wa.send_text.side_effect = requests.exceptions.HTTPError(response=SimpleNamespace(status_code=429))
        with self.assertRaises(MetaRateLimitError):
            CampaignOrchestrator().dispatch_one(self.recipient, wa, _OpenLimiter())
        self.recipient.refresh_from_db()
        self.assertEqual(self.recipient.delivery_status, 'pending')

        wa.send_text.side_effect, wa.send_text.return_value = None, {'messages': [{'id': 'wamid.2'}]}
        CampaignOrchestrator().dispatch_one(self.recipient, wa, _OpenLimiter())
        self.recipient.refresh_from_db()
        self.assertEqual((self.recipient.delivery_status, self.recipient.meta_message_id), ('sent', 'wamid.2'))

    def test_other_send_failure_is_recorded_failed(self):
        from apps.campaigns.campaign_manager import CampaignOrchestrator
        wa = MagicMock()
        wa.send_text.side_effect = RuntimeError('boom')
        CampaignOrchestrator().dispatch_one(self.recipient, wa, _OpenLimiter())
        self.recipient.refresh_from_db()
        self.assertEqual(self.recipient.delivery_status, 'failed')


# ── QA-BE-034: stored text is not PDF markup ──────────────────────────────────

class PdfMarkupTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()

    def _no_link(self, pdf):
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertNotIn(b'/URI', pdf)              # no link annotation (the name may sit in /Author as text)

    def test_monthly_report_org_name(self):
        from apps.reports.tasks import _build_monthly_pdf
        self.org.name = f'Acme {_EVIL}'
        self._no_link(_build_monthly_pdf(self.org, {}, 'November 2026'))
        self.org.name = 'Smith & <Sons'                       # aborted the whole PDF before
        self.assertTrue(_build_monthly_pdf(self.org, {}, 'November 2026').startswith(b'%PDF'))

    def test_report_content_values(self):
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate
        import io
        from apps.reports.tasks import _content_to_story
        st = getSampleStyleSheet()
        story = _content_to_story({'summary': _EVIL, 'notes': [_EVIL, 'a < b'], 'error': 'x & <y'},
                                  st['Heading2'], st['BodyText'])
        buf = io.BytesIO()
        SimpleDocTemplate(buf).build(story)
        self._no_link(buf.getvalue())

    def test_trust_certificate_org_name_and_flags(self):
        from apps.verification.certificate import generate_trust_certificate
        from apps.verification.models import Verification
        from tests.factories import make_property, make_scan
        self.org.name = f'Acme {_EVIL}'
        self.org.save(update_fields=['name'])
        prop = make_property(org=self.org)
        _, v = make_scan(prop, self.dev)
        v.status, v.verified_at, v.signal_score, v.fraud_flags = (Verification.Status.PASSED, timezone.now(), 80,
                                                                  [_EVIL, 'Smith & <Sons'])
        v.save()
        self._no_link(generate_trust_certificate(v))

    def test_audit_pdf_org_name(self):
        from apps.audit.pdf import OrgBrandContext, generate_audit_pdf_bytes
        from apps.audit.services import AuditEngine
        data = AuditEngine.run(city='lahore', location='dha', property_type='house',
                               estimated_value=5_000_000, value_currency='PKR', area_marla=10)
        self._no_link(generate_audit_pdf_bytes(data, brand_context=OrgBrandContext(org_name=f'Acme {_EVIL}')))
        generate_audit_pdf_bytes(data, brand_context=OrgBrandContext(org_name='Smith & <Sons'))


# ── QA-BE-035: what reaches Sentry ────────────────────────────────────────────

class _Capture:
    """A Sentry transport that keeps events in memory."""
    events = []

    def __init__(self, *a, **k):
        pass

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.headers.get('type') == 'event':
                _Capture.events.append(item.payload.json)

    def flush(self, *a, **k):
        pass

    def kill(self):
        pass

    def is_healthy(self):
        return True

    def record_lost_event(self, *a, **k):
        pass


class SentryPrivacyTest(SimpleTestCase):
    def setUp(self):
        import sentry_sdk
        from sentry_sdk.transport import Transport
        from apps.core.log_filters import sentry_privacy_options
        transport = type('T', (_Capture, Transport), {})
        _Capture.events = []
        sentry_sdk.init(dsn='https://public@sentry.invalid/1', transport=transport, default_integrations=False,
                        **sentry_privacy_options())
        self.addCleanup(sentry_sdk.init)                        # back to a disabled client

    def _raise_with_personal_locals(self):
        phone = '+92300' + '1234567'                            # built at run time: source lines are sent too
        body = 'my CNIC is ' + '35202-' + '1234567-1'           # noqa: F841 - a frame local
        raise ValueError(f'no lead for {phone}')

    def test_error_event_has_no_frame_locals_and_masks_text(self):
        import sentry_sdk
        try:
            self._raise_with_personal_locals()
        except ValueError:
            sentry_sdk.capture_exception()
        sentry_sdk.flush()
        self.assertEqual(len(_Capture.events), 1)
        raw = str(_Capture.events[0])
        self.assertNotIn('923001234567', raw)
        self.assertNotIn('35202-1234567-1', raw)
        frames = _Capture.events[0]['exception']['values'][0]['stacktrace']['frames']
        self.assertTrue(frames and all('vars' not in f for f in frames))

    def test_breadcrumbs_and_extra_masked(self):
        import sentry_sdk
        sentry_sdk.add_breadcrumb(message='send to +447700900123 failed', category='wa')
        with sentry_sdk.new_scope() as scope:
            scope.set_extra('to', 'sana.khan@example.com')
            sentry_sdk.capture_message('delivery failed')
        sentry_sdk.flush()
        raw = str(_Capture.events[-1])
        self.assertNotIn('447700900123', raw)
        self.assertNotIn('sana.khan@', raw)



class InboundLogTextTest(TestCase):
    def test_message_text_not_logged_for_malformed_inbound(self):
        from apps.whatsapp.tasks import process_incoming_whatsapp_task
        with self.assertLogs('apps.whatsapp.tasks', level='WARNING') as logs:
            process_incoming_whatsapp_task.run({'type': 'text', 'text': {'body': 'secret plans'}}, 'pnid')
        self.assertNotIn('secret plans', '\n'.join(logs.output))


class InventoryWebhookWithoutSecretTest(TestCase):
    def test_refused(self):
        from django.core.exceptions import PermissionDenied
        from apps.inventory.models import ExternalPlatformConnection
        from apps.inventory.webhook_pipeline import PropertyWebhookPipeline
        _, org = make_developer()
        conn = ExternalPlatformConnection.objects.create(org=org, platform='zameen', api_key='k', api_secret='')
        with self.assertRaises(PermissionDenied):
            PropertyWebhookPipeline().handle_inbound(conn, b'{"id": "x"}', '')


# ── QA-BE-036: the client address behind the proxy ────────────────────────────

from django.conf import settings as _settings
from django.test import RequestFactory

_ONE_PROXY = {**_settings.REST_FRAMEWORK, 'NUM_PROXIES': 1}


def _req(xff=None, remote='172.18.0.1'):
    extra = {'REMOTE_ADDR': remote}
    if xff is not None:
        extra['HTTP_X_FORWARDED_FOR'] = xff
    return RequestFactory().post('/api/v1/auth/login/', **extra)


class ClientIpTest(SimpleTestCase):
    @override_settings(REST_FRAMEWORK=_ONE_PROXY)
    def test_proxy_added_entry_is_used_not_the_spoofed_one(self):
        from apps.core.client_ip import client_ip
        self.assertEqual(client_ip(_req('203.0.113.9')), '203.0.113.9')
        self.assertEqual(client_ip(_req('127.0.0.1, 203.0.113.9')), '203.0.113.9')
        self.assertEqual(client_ip(_req('198.51.100.7, 10.0.0.1, 203.0.113.9')), '203.0.113.9')
        self.assertEqual(client_ip(_req()), '172.18.0.1')                    # internal probe, no proxy

    def test_no_proxy_uses_the_socket(self):
        from apps.core.client_ip import client_ip
        self.assertEqual(client_ip(_req('198.51.100.7', remote='203.0.113.9')), '203.0.113.9')

    @override_settings(REST_FRAMEWORK=_ONE_PROXY)
    def test_drf_rate_limit_key_ignores_the_spoofed_part(self):
        from rest_framework.request import Request
        from rest_framework.throttling import AnonRateThrottle
        keys = {AnonRateThrottle().get_cache_key(Request(_req(f'10.9.8.{i}, 203.0.113.9')), None) for i in range(5)}
        self.assertEqual(len(keys), 1)


@override_settings(REST_FRAMEWORK=_ONE_PROXY, CACHES=_LOCMEM)
class AuthFailureBlockTest(TestCase):
    def test_spoofed_header_cannot_block_someone_else_or_claim_loopback(self):
        from django.core.cache import cache
        from apps.security.exception_handler import _record_auth_failure
        from apps.security.rate_limiter import ConsecutiveAuthFailureLimiter
        cache.clear()
        # public addresses: ipaddress counts the documentation ranges as private, which the handler skips
        for _ in range(5):
            _record_auth_failure(_req('81.2.69.142, 81.2.69.160'))           # attacker names a victim
            _record_auth_failure(_req('127.0.0.1, 81.2.69.161'))             # attacker claims loopback
        self.assertFalse(ConsecutiveAuthFailureLimiter.is_blocked('81.2.69.142'))
        self.assertTrue(ConsecutiveAuthFailureLimiter.is_blocked('81.2.69.160'))
        self.assertTrue(ConsecutiveAuthFailureLimiter.is_blocked('81.2.69.161'))
