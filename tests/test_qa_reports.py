"""
QA engagement 2026-12-15, reports review.

QA-BE-015: a CSV export is built from live data at download, but the right to export was checked only when
the report was created. Report rows do not expire, so an owner or admin who was removed or demoted kept
downloading the organization's current leads (names, phones) with an old report id.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_developer, make_lead, make_membership, make_user

V1 = '/api/v1'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


class ExportRightCheckedAtDownloadTest(TestCase):
    def setUp(self):
        _, self.org = make_developer()
        self.admin = make_user(role='agent')
        self.m = make_membership(self.admin, self.org, role=M.Role.ORG_ADMIN)
        make_lead(make_user(role='client'), org=self.org)

    def start(self):
        r = api(self.admin, self.org).post(f'{V1}/reports/generate/', {'report_type': 'leads_csv'}, format='json')
        self.assertEqual(r.status_code, 202, r.data)
        return r.data['download']

    def download(self, url, org=None):
        return api(self.admin, org).get(url)

    def test_an_admin_downloads(self):
        r = self.download(self.start(), self.org)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(b''.join(r.streaming_content).startswith(b'id,name,phone'))

    def test_removed_from_the_organization(self):
        url = self.start()
        M.objects.filter(pk=self.m.pk).update(is_active=False)
        self.assertEqual(self.download(url, self.org).status_code, 403)
        self.assertEqual(self.download(url).status_code, 403)

    def test_demoted_to_agent(self):
        url = self.start()
        M.objects.filter(pk=self.m.pk).update(role=M.Role.AGENT)
        self.assertEqual(self.download(url, self.org).status_code, 403)

    def test_another_organization_selected_still_downloads_this_ones(self):
        _, other = make_developer(org_name='Other')
        make_membership(self.admin, other, role=M.Role.AGENT)
        self.assertEqual(self.download(self.start(), other).status_code, 200)


class ComplianceCsvFormulaTest(TestCase):
    """QA-BE-016: a buyer's own name is screened and exported; a formula in it must not run in a spreadsheet."""

    def test_screening_export_neutralises_formulas(self):
        from apps.compliance.models import SanctionScreeningResult
        owner, org = make_developer()
        SanctionScreeningResult.objects.create(screened_name='=HYPERLINK("http://x.test","open")', org=org,
                                               risk_score=10)
        r = api(owner, org).get(f'{V1}/compliance/screenings/export/')
        self.assertEqual(r.status_code, 200, getattr(r, 'data', None))
        body = r.content.decode()
        self.assertIn('\'=HYPERLINK', body)
        self.assertNotIn(',=HYPERLINK', body)
        self.assertIn(',10,', body)                                       # numbers unchanged
        self.assertEqual(r['Cache-Control'], 'private, no-store')


class MonthlyReportUrlTest(TestCase):
    """QA-BE-017: a monthly report PDF is public at its URL, so the URL must not follow from the org and month."""

    def test_public_id_has_a_random_part(self):
        from datetime import date
        from types import SimpleNamespace
        from unittest.mock import patch
        from apps.reports.tasks import _upload_monthly_pdf
        report = SimpleNamespace(organization_id='0f8fad5b-d9cb-469f-a165-70867728950e', period_start=date(2026, 11, 1))
        with patch('cloudinary.uploader.upload', return_value={'secure_url': 'https://res.cloudinary.com/x'}) as up:
            _upload_monthly_pdf(report, b'%PDF')
            _upload_monthly_pdf(report, b'%PDF')
        first, second = (c.kwargs['public_id'] for c in up.call_args_list)
        self.assertRegex(first, r'^monthly_reports/0f8fad5b-d9cb-469f-a165-70867728950e/[0-9a-f]{32}/2026-11-01$')
        self.assertNotEqual(first, second)


# ── Owner 2026-12-15: confidential PDFs private, read through short-lived signed links ──────────────────

from unittest.mock import patch                                                        # noqa: E402
from urllib.parse import parse_qs, urlparse                                           # noqa: E402

from django.test import override_settings                                             # noqa: E402

CLOUD = {'CLOUD_NAME': 'democloud', 'API_KEY': '1234', 'API_SECRET': 'not-a-real-secret'}
PRIVATE = 'https://res.cloudinary.com/democloud/raw/authenticated/s--AbC12345--/v1700000000/reports/r1.pdf'
PUBLIC = 'https://res.cloudinary.com/democloud/raw/upload/v1700000000/reports/old.pdf'


def _query(url):
    u = urlparse(url)
    return u, {k: v[0] for k, v in parse_qs(u.query).items()}


@override_settings(CLOUDINARY_STORAGE=CLOUD)
class PrivatePdfTest(TestCase):
    def test_uploads_are_private(self):
        from types import SimpleNamespace
        from datetime import date
        from apps.audit.gateway import AuditMediaGateway
        from apps.reports.tasks import _save_pdf, _upload_monthly_pdf
        with patch('cloudinary.uploader.upload', return_value={'secure_url': PRIVATE}) as up:
            _save_pdf(SimpleNamespace(id='r1'), b'%PDF')
            _upload_monthly_pdf(SimpleNamespace(organization_id='o1', period_start=date(2026, 11, 1)), b'%PDF')
            AuditMediaGateway.upload_to_cloudinary(b'%PDF', 7, 'o1')
        self.assertEqual(up.call_count, 3)
        for call in up.call_args_list:
            self.assertEqual(call.kwargs['type'], 'authenticated')
            self.assertEqual(call.kwargs['resource_type'], 'raw')

    def test_signed_link_expires_and_names_the_file(self):
        import time
        from apps.core.private_files import signed_url
        u, q = _query(signed_url(PRIVATE, 600))
        self.assertEqual((u.scheme, u.hostname, u.path), ('https', 'api.cloudinary.com', '/v1_1/democloud/raw/download'))
        self.assertEqual(q['public_id'], 'reports/r1.pdf')
        self.assertEqual(q['type'], 'authenticated')
        self.assertAlmostEqual(int(q['expires_at']), int(time.time()) + 600, delta=5)
        self.assertIn('signature', q)
        self.assertNotIn('not-a-real-secret', signed_url(PRIVATE, 600))

    def test_older_public_files_and_empty_values(self):
        from apps.core.private_files import signed_url
        self.assertEqual(signed_url(PUBLIC, 60), PUBLIC)
        self.assertIsNone(signed_url('', 60))
        self.assertIsNone(signed_url(None, 60))

    def test_api_hands_out_signed_links_only(self):
        from apps.reports.models import MonthlyReport, Report
        owner, org = make_developer()
        rep = Report.objects.create(user=owner, organization=org, report_type='property_analysis',
                                    status=Report.Status.READY, file_url=PRIVATE)
        MonthlyReport.objects.create(organization=org, period_start='2026-11-01', period_end='2026-11-30',
                                     status=MonthlyReport.Status.READY, pdf_url=PRIVATE)
        c = api(owner, org)
        status_url = c.get(f'{V1}/reports/{rep.pk}/').data['file_url']
        mine_url = c.get(f'{V1}/reports/mine/').data[0]['file_url']
        monthly_url = c.get(f'{V1}/reports/monthly/').data[0]['pdf_url']
        redirect = c.get(f'{V1}/reports/{rep.pk}/download/')
        self.assertEqual(redirect.status_code, 302)
        for link, ttl in ((status_url, 3600), (mine_url, 3600), (monthly_url, 3600), (redirect['Location'], 300)):
            u, q = _query(link)
            self.assertEqual(u.hostname, 'api.cloudinary.com')
            self.assertLessEqual(int(q['expires_at']) - __import__('time').time(), ttl + 5)

    def test_report_ready_message_carries_no_file_link(self):
        from apps.reports.models import Report
        from apps.reports.tasks import _notify_user
        owner, org = make_developer()
        rep = Report.objects.create(user=owner, organization=org, report_type='tax_advisory',
                                    status=Report.Status.READY, file_url=PRIVATE)
        with patch('apps.notifications.services.notify_user') as notify:
            _notify_user(rep)
        message = notify.call_args.kwargs['message']
        self.assertNotIn('http', message)
        self.assertEqual(notify.call_args.kwargs['path'], f'/w/{org.pk}/reports')

    def test_audit_whatsapp_link_is_signed_for_30_days(self):
        import time
        from apps.audit.gateway import AuditMediaGateway
        client = __import__('unittest.mock', fromlist=['MagicMock']).MagicMock()
        with patch('apps.whatsapp.client.get_wa_client', return_value=client):
            AuditMediaGateway.send_fallback_link('+971500000001', PRIVATE, org=None)
        body = client.send_text.call_args.args[1]
        link = body.split('Download here: ')[1].split()[0]
        _, q = _query(link)
        self.assertAlmostEqual(int(q['expires_at']), int(time.time()) + 30 * 86400, delta=5)

    def test_erasure_deletes_private_files_by_their_type(self):
        from apps.compliance.cloud_files import delete, parse
        self.assertEqual(parse(PRIVATE), ('raw', 'reports/r1.pdf'))
        self.assertEqual(parse(PUBLIC), ('raw', 'reports/old.pdf'))
        with patch('cloudinary.uploader.destroy', return_value={'result': 'ok'}) as destroy:
            self.assertTrue(delete(PRIVATE))
            self.assertTrue(delete(PUBLIC))
        self.assertEqual([c.kwargs['type'] for c in destroy.call_args_list], ['authenticated', 'upload'])


# ── QA-BE-019: an AI property audit's PDF could not be opened in production ─────────────────────────────

class AuditPdfReachableTest(TestCase):
    """The reply linked to the signed-in download (401 from WhatsApp), which redirected to /media/ (404 in
    production). Now: private at Cloudinary with a 30-day signed link; the download answers the file."""

    AUDIT = dict(city='Lahore', location='DHA Phase 5', estimated_value_pkr=30_000_000,
                 property_type='residential', area_marla=10)

    def setUp(self):
        from tests.factories import make_client
        self.user = make_client(phone='+923001234596')

    def _confirmed_audit(self):
        from apps.ai import confirmation
        from apps.ai._tools_context import set_context
        from apps.ai.models import PendingAction
        from apps.ai.tools import generate_property_audit
        from tests.test_ai_side_effect_guards import _turn
        _turn(self.user, 'audit it')
        set_context(self.user, '+923001234596', org=None, message='audit it')
        with patch('apps.audit.pdf.generate_audit_pdf_bytes', return_value=b'%PDF-1.4 audit'):
            proposal = generate_property_audit(**self.AUDIT)
            return confirmation.confirm(PendingAction.objects.get(pk=proposal['pending_action_id']), 'message')

    @override_settings(CLOUDINARY_STORAGE=CLOUD)
    def test_whatsapp_reply_carries_a_30_day_signed_link(self):
        import time
        from apps.audit.models import PropertyAudit
        with patch('cloudinary.uploader.upload', return_value={'secure_url': PRIVATE}) as up:
            result = self._confirmed_audit()
        self.assertTrue(result['success'], result)
        self.assertEqual(up.call_args.kwargs['type'], 'authenticated')
        audit = PropertyAudit.objects.get()
        self.assertEqual(audit.cloudinary_url, PRIVATE)
        self.assertFalse(audit.pdf_file)
        link = result['whatsapp_summary'].split('(link valid for 30 days): ')[1].split()[0]
        u, q = _query(link)
        self.assertEqual(u.hostname, 'api.cloudinary.com')
        self.assertAlmostEqual(int(q['expires_at']), int(time.time()) + 30 * 86400, delta=5)
        self.assertNotIn('/api/v1/audit/download/', result['whatsapp_summary'])

    @override_settings(CLOUDINARY_STORAGE={'CLOUD_NAME': '', 'API_KEY': '', 'API_SECRET': ''})
    def test_without_cloudinary_the_team_download_answers_the_file(self):
        from apps.audit.models import PropertyAudit
        result = self._confirmed_audit()
        self.assertTrue(result['success'], result)
        audit = PropertyAudit.objects.get()
        self.assertTrue(audit.pdf_file)
        try:
            r = api(self.user).get(f'{V1}/audit/download/{audit.pk}/')
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r['Content-Type'], 'application/pdf')
            self.assertEqual(r.content, b'%PDF-1.4 audit')
            self.assertEqual(r['Cache-Control'], 'private, no-store')
        finally:
            audit.pdf_file.delete(save=False)

    @override_settings(CLOUDINARY_STORAGE=CLOUD)
    def test_download_reads_the_private_file_through_a_short_link(self):
        from apps.audit.models import PropertyAudit
        audit = PropertyAudit.objects.create(user=self.user, city='Lahore', location='DHA', property_type='house',
                                             estimated_value=1_000_000, cloudinary_url=PRIVATE)
        with patch('apps.audit.tasks._download_report', return_value=b'%PDF-1.4 private') as fetch:
            r = api(self.user).get(f'{V1}/audit/download/{audit.pk}/')
        self.assertEqual((r.status_code, r.content), (200, b'%PDF-1.4 private'))
        u, q = _query(fetch.call_args.args[0])
        self.assertEqual(u.hostname, 'api.cloudinary.com')
        self.assertLessEqual(int(q['expires_at']) - __import__('time').time(), 305)
        with patch('apps.audit.tasks._download_report', side_effect=OSError):
            r = api(self.user).get(f'{V1}/audit/download/{audit.pk}/')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (502, 'audit.pdf_unavailable'))


# ── Owner 2026-12-15: client WhatsApp media private, staff read it through signed links ────────────────

PRIVATE_IMG = 'https://res.cloudinary.com/democloud/image/authenticated/s--Xy12Ab34--/v1700000000/wa-media/9876543210.jpg'


@override_settings(CLOUDINARY_STORAGE=CLOUD)
class PrivateClientMediaTest(TestCase):
    def test_media_is_uploaded_private(self):
        from apps.whatsapp.media_services import WhatsAppMediaDownloader
        with patch('cloudinary.uploader.upload', return_value={'secure_url': PRIVATE_IMG}) as up:
            self.assertEqual(WhatsAppMediaDownloader._upload_to_cloudinary(b'\xff\xd8', '9876543210', 'image/jpeg'),
                             PRIVATE_IMG)
        self.assertEqual((up.call_args.kwargs['type'], up.call_args.kwargs['resource_type']), ('authenticated', 'image'))

    def test_image_link_names_id_and_format(self):
        from apps.core.private_files import signed_url
        u, q = _query(signed_url(PRIVATE_IMG, 3600))
        self.assertEqual(u.path, '/v1_1/democloud/image/download')
        self.assertEqual((q['public_id'], q['format'], q['type']), ('wa-media/9876543210', 'jpg', 'authenticated'))

    def test_thread_api_returns_a_signed_link(self):
        from apps.leads.models import Lead                                                   # noqa: F401
        from apps.whatsapp.history import record
        from apps.whatsapp.models import WhatsAppSession
        from tests.factories import make_client
        owner, org = make_developer()
        person = make_client()
        s = WhatsAppSession.objects.create(phone=person.phone.lstrip('+'), user=person, organization=org)
        record(s, direction='inbound', body='', msg_type='image', wa_message_id='img1', media_url=PRIVATE_IMG)
        r = api(owner, org).get(f'{V1}/whatsapp/history/{s.pk}/')
        self.assertEqual(r.status_code, 200, getattr(r, 'data', None))
        link = next(m['media_url'] for m in r.data['messages']['results'] if m['wa_message_id'] == 'img1')
        u, q = _query(link)
        self.assertEqual(u.hostname, 'api.cloudinary.com')
        self.assertIn('expires_at', q)
