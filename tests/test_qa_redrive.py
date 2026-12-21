"""QA-BE-043 (QA engagement 2026-12-16): work queued with a direct .delay() and lost on the way.

Found in the background-job resilience drill: a report or a campaign whose Celery message never ran
(broker restart, worker killed, retries exhausted) stayed "pending" / "sending" for ever. Beat sweeps now
re-queue it; a claim in each task makes a re-queued or duplicated message act once.
"""
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.campaigns.models import Campaign, CampaignRecipient
from apps.leads.models import Lead
from apps.notifications.models import Notification
from apps.reports.models import Report
from tests.factories import make_developer, make_user

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
_UPLOAD = {'secure_url': 'https://x/r.pdf', 'public_id': 'r', 'version': 1}


@override_settings(CACHES=_LOCMEM)
class ReportRedriveTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()

    def _report(self, minutes_old, status=Report.Status.PENDING):
        r = Report.objects.create(user=self.dev, organization=self.org, report_type='tax_advisory', status=status)
        Report.objects.filter(pk=r.pk).update(created_at=timezone.now() - timedelta(minutes=minutes_old))
        return r

    def _sweep(self):
        from apps.reports import tasks
        queued = []
        with patch.object(tasks.generate_report_task, 'delay', side_effect=queued.append):
            result = tasks.redrive_stalled_reports()
        return queued, result

    def test_lost_report_is_requeued_and_completes(self):
        """The message never reached a worker: the sweep queues it again and the report becomes ready."""
        from apps.reports.tasks import generate_report_task
        lost = self._report(minutes_old=20)
        fresh = self._report(minutes_old=2)
        queued, _ = self._sweep()
        self.assertEqual(queued, [str(lost.pk)])                     # a fresh one is left to its own message
        with patch('cloudinary.uploader.upload', return_value=_UPLOAD):
            generate_report_task(queued[0])
        lost.refresh_from_db()
        self.assertEqual(lost.status, Report.Status.READY)
        self.assertEqual(self._sweep()[0], [])
        fresh.refresh_from_db()
        self.assertEqual(fresh.status, Report.Status.PENDING)

    def test_requeued_copy_and_original_notify_once(self):
        """The original message turns up after the sweep re-queued it: one report built, one notification."""
        from apps.reports.tasks import generate_report_task
        r = self._report(minutes_old=20)
        with patch('cloudinary.uploader.upload', return_value=_UPLOAD) as up:
            generate_report_task(str(r.pk))
            generate_report_task(str(r.pk))
        self.assertEqual(up.call_count, 1)
        self.assertEqual(Notification.objects.filter(user=self.dev, event='report.ready').count(), 1)

    def test_report_stuck_past_give_up_age_fails_and_says_so(self):
        generating = self._report(minutes_old=90, status=Report.Status.GENERATING)
        pending = self._report(minutes_old=90)
        ready = self._report(minutes_old=90, status=Report.Status.READY)
        queued, result = self._sweep()
        self.assertEqual((queued, result), ([], {'requeued': 0, 'failed': 2}))
        for r in (generating, pending):
            r.refresh_from_db()
            self.assertEqual(r.status, Report.Status.FAILED)
        ready.refresh_from_db()
        self.assertEqual(ready.status, Report.Status.READY)
        self.assertEqual(Notification.objects.filter(user=self.dev, event='report.failed').count(), 2)
        self.assertEqual(self._sweep()[1], {'requeued': 0, 'failed': 0})   # told once

    def test_generating_report_within_give_up_age_is_left_alone(self):
        r = self._report(minutes_old=20, status=Report.Status.GENERATING)
        self.assertEqual(self._sweep(), ([], {'requeued': 0, 'failed': 0}))
        r.refresh_from_db()
        self.assertEqual(r.status, Report.Status.GENERATING)


class _OpenLimiter:
    def acquire(self, *_):
        return True


@override_settings(CACHES=_LOCMEM)
class CampaignRedriveTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()

    def _campaign(self, minutes_idle, status=Campaign.Status.SENDING):
        c = Campaign.objects.create(organization=self.org, created_by=self.dev, name='C', message_template='Hi',
                                    status=status)
        Campaign.objects.filter(pk=c.pk).update(updated_at=timezone.now() - timedelta(minutes=minutes_idle))
        return c

    def _sweep(self, now=None):
        from apps.campaigns import tasks
        queued = []
        with patch.object(tasks.dispatch_campaign_to_recipients, 'delay', side_effect=queued.append):
            tasks.redrive_stalled_campaigns(now=now)
        return queued

    def test_stalled_sending_campaign_is_requeued_once(self):
        stalled = self._campaign(minutes_idle=20)
        self._campaign(minutes_idle=2)                                  # a run is under way
        self._campaign(minutes_idle=60, status=Campaign.Status.SENT)
        now = timezone.now()
        self.assertEqual(self._sweep(now), [str(stalled.pk)])
        self.assertEqual(self._sweep(now), [])                         # a second sweep does not queue it again

    def test_requeued_campaign_sends_only_what_is_left_and_finishes(self):
        """Half sent before the worker died: the re-driven run sends the rest and closes the campaign."""
        c = self._campaign(minutes_idle=20)
        rows = []
        for i, st in enumerate(('sent', 'pending')):
            buyer = make_user(phone=f'+92300111220{i}')
            lead = Lead.objects.create(user=buyer, organization=self.org, status='warm')
            rows.append(CampaignRecipient.objects.create(campaign=c, lead=lead, phone=buyer.phone,
                                                         delivery_status=st))
        self.assertEqual(self._sweep(), [str(c.pk)])
        wa = MagicMock()
        wa.send_text.return_value = {'messages': [{'id': 'wamid.9'}]}
        from apps.campaigns import tasks
        with patch('apps.whatsapp.client.get_wa_client', return_value=wa), \
                patch('apps.campaigns.campaign_manager.MetaTierRateLimiter', return_value=_OpenLimiter()), \
                patch('apps.campaigns.campaign_manager.CampaignOrchestrator.build_recipients', return_value=2):
            tasks.dispatch_campaign_to_recipients(str(c.pk))
        self.assertEqual(wa.send_text.call_count, 1)
        c.refresh_from_db()
        self.assertEqual((c.status, c.sent_count), (Campaign.Status.SENT, 2))

    def test_dispatch_run_is_a_heartbeat(self):
        c = self._campaign(minutes_idle=20)
        from apps.campaigns import tasks
        with patch('apps.whatsapp.client.get_wa_client', return_value=MagicMock()), \
                patch('apps.campaigns.campaign_manager.CampaignOrchestrator.build_recipients', return_value=0):
            tasks.dispatch_campaign_to_recipients(str(c.pk))
        self.assertEqual(self._sweep(), [])

    def test_scheduled_dispatch_starts_the_clock(self):
        """A campaign created long ago and due now is not re-driven the moment beat moves it to SENDING."""
        c = self._campaign(minutes_idle=600, status=Campaign.Status.SCHEDULED)
        Campaign.objects.filter(pk=c.pk).update(scheduled_at=timezone.now() - timedelta(minutes=1))
        from apps.campaigns import tasks
        with patch.object(tasks.dispatch_campaign_to_recipients, 'delay'):
            self.assertEqual(tasks.dispatch_scheduled_campaigns(), 1)
        self.assertEqual(self._sweep(), [])

    def test_send_now_starts_the_clock(self):
        from rest_framework.test import APIClient
        c = self._campaign(minutes_idle=600, status=Campaign.Status.DRAFT)
        client = APIClient()
        client.force_authenticate(self.dev)
        from apps.campaigns import tasks
        with patch('apps.whatsapp.client.org_can_send', return_value=True), \
                patch.object(tasks.dispatch_campaign_to_recipients, 'delay'):
            r = client.post(f'/api/v1/campaigns/{c.pk}/send/', HTTP_X_ORGANIZATION_ID=str(self.org.pk))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._sweep(), [])


class BeatScheduleTest(TestCase):
    def test_sweeps_are_scheduled(self):
        tasks = {e['task'] for e in settings.CELERY_BEAT_SCHEDULE.values()}
        self.assertIn('apps.campaigns.tasks.redrive_stalled_campaigns', tasks)
        self.assertIn('apps.reports.tasks.redrive_stalled_reports', tasks)


@override_settings(CACHES=_LOCMEM)
class CertificateRedriveTest(TestCase):
    def setUp(self):
        from tests.factories import make_live_property
        self.dev, self.org = make_developer()
        self.prop = make_live_property(org=self.org)

    def _v(self, minutes_ago, url='', status='passed'):
        from apps.verification.models import Verification
        return Verification.objects.create(property=self.prop, status=status, certificate_url=url,
                                           verified_at=timezone.now() - timedelta(minutes=minutes_ago))

    def _sweep(self):
        from apps.verification import tasks
        queued = []
        with patch.object(tasks.generate_certificate_task, 'delay', side_effect=queued.append):
            tasks.redrive_missing_certificates()
        return queued

    def test_passed_without_certificate_is_requeued_and_completes(self):
        lost = self._v(30)
        self._v(30, url='https://x/c.pdf')                          # has one
        self._v(2)                                                  # its own message may still be on the way
        self._v(30, status='failed')
        self._v(60 * 24 * 8)                                        # outside the window
        queued = self._sweep()
        self.assertEqual(queued, [str(lost.pk)])
        from apps.verification.tasks import generate_certificate_task
        with patch('cloudinary.uploader.upload', return_value={'secure_url': 'https://x/new.pdf'}):
            generate_certificate_task(queued[0])
        lost.refresh_from_db()
        self.assertEqual(lost.certificate_url, 'https://x/new.pdf')
        self.assertEqual(self._sweep(), [])

    def test_certificate_endpoint_then_answers(self):
        from rest_framework.test import APIClient
        self._v(30)
        client = APIClient()
        client.force_authenticate(self.dev)
        url, org = f'/api/v1/verification/{self.prop.pk}/certificate/', str(self.org.pk)
        r = client.get(url, HTTP_X_ORGANIZATION_ID=org)
        self.assertEqual(r.status_code, 202, r.content)                 # "being generated"
        from apps.verification.tasks import generate_certificate_task
        with patch('cloudinary.uploader.upload', return_value={'secure_url': 'https://x/new.pdf'}):
            for pk in self._sweep():
                generate_certificate_task(pk)
        r = client.get(url, HTTP_X_ORGANIZATION_ID=org)
        self.assertEqual((r.status_code, r.json()['certificate_url']), (200, 'https://x/new.pdf'))

    def test_scheduled(self):
        self.assertIn('apps.verification.tasks.redrive_missing_certificates',
                      {e['task'] for e in settings.CELERY_BEAT_SCHEDULE.values()})
