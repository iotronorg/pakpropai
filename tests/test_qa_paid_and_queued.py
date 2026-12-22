"""
QA-BE-056: a Stripe event and what it does are saved together. QA-BE-057: going live is not lost with its queued task.
QA-BE-058: a verification decision is saved with its notice. QA-BE-059: one supported Graph API version, one setting.
"""
import pathlib
import re
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import OrgSubscription, WebhookEvent
from apps.billing.stripe_service import StripeService
from apps.notifications.models import Notification
from apps.organizations.models import OrgProvisioningRecord
from apps.verification.models import Verification
from apps.whatsapp import tasks as T
from tests.factories import make_developer, make_property, make_user

DELAY = 'apps.whatsapp.tasks.provision_organization_live.delay'


class Killed(BaseException):
    """The process went away: nothing after this line runs, no ``except Exception`` either."""


class StripeEventTest(TestCase):
    def setUp(self):
        _, self.org = make_developer()
        session = {'metadata': {'org_id': str(self.org.pk), 'plan': 'basic'}, 'subscription': 'sub_1',
                   'customer': 'cus_1', 'payment_status': 'paid'}
        self.event = SimpleNamespace(id='evt_1', type='checkout.session.completed', data=SimpleNamespace(object=session))

    def deliver(self):
        with patch.object(StripeService, 'construct_webhook_event', return_value=self.event), \
                patch('apps.billing.stripe_service.as_dict', side_effect=lambda o: o):
            return APIClient().post('/api/v1/billing/webhook/stripe/', {}, format='json')

    def plan(self):
        self.org.refresh_from_db()
        return self.org.plan

    def test_a_process_killed_half_way_leaves_the_retry_work_to_do(self):
        with patch.object(OrgSubscription, 'save', side_effect=Killed), self.assertRaises(Killed):
            self.deliver()
        self.assertFalse(WebhookEvent.objects.filter(event_id='evt_1').exists())
        with patch(DELAY):
            self.assertEqual(self.deliver().status_code, 200)
        self.assertEqual(self.plan(), 'basic')

    def test_the_plan_does_not_depend_on_the_queue_and_going_live_is_swept(self):
        with patch(DELAY, side_effect=ConnectionError), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.deliver().status_code, 200)
        self.assertEqual(self.plan(), 'basic')
        with patch(DELAY) as again:
            self.assertEqual(T.redrive_stalled_provisioning(), 0)                         # not yet
            self.assertEqual(T.redrive_stalled_provisioning(timezone.now() + timedelta(minutes=16)), 1)
        again.assert_called_once_with(str(self.org.pk))

    def test_a_second_delivery_does_nothing(self):
        with patch(DELAY) as go, self.captureOnCommitCallbacks(execute=True):
            self.deliver()
            self.deliver()
        self.assertEqual((go.call_count, WebhookEvent.objects.count()), (1, 1))


class ProvisioningSweepTest(TestCase):
    def setUp(self):
        _, self.org = make_developer()
        self.record = OrgProvisioningRecord.get_or_create_for_org(self.org)

    def swept(self, mode, **age):
        OrgProvisioningRecord.objects.filter(pk=self.record.pk).update(operational_mode=mode,
                                                                       updated_at=timezone.now() - timedelta(**age))
        with patch(DELAY) as again:
            T.redrive_stalled_provisioning()
        return again.called

    def test_only_unfinished_recent_ones(self):
        self.assertTrue(self.swept('provisioning', minutes=20))
        self.assertTrue(self.swept('sandbox', minutes=20))
        self.assertFalse(self.swept('provisioning', minutes=5))
        self.assertFalse(self.swept('sandbox', days=4))
        self.assertFalse(self.swept('failed', minutes=20))
        self.assertFalse(self.swept('production', minutes=20))

    def test_out_of_retries_is_shown_as_failed(self):
        with patch('apps.whatsapp.production_provisioner.ProductionProvisioningService.run', side_effect=KeyError('x')), \
                self.assertRaises(KeyError):
            T.provision_organization_live.apply(args=[str(self.org.pk)], retries=3)
        self.record.refresh_from_db()
        self.org.refresh_from_db()
        self.assertEqual((self.record.operational_mode, self.org.operational_mode), ('failed', 'failed'))
        self.assertNotIn('KeyError', self.record.error_detail)


class VerificationNoticeTest(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.admin = make_user(role='admin', platform_role='compliance_admin')
        self.client = APIClient(raise_request_exception=False)
        self.client.force_authenticate(self.admin)

    def pending(self):
        return Verification.objects.create(property=make_property(owner=self.owner), requested_by=self.owner)

    def notices(self):
        return Notification.objects.filter(user=self.owner, title__startswith='Property Verification').count()

    def test_decided_and_told_while_the_queue_is_down(self):
        v, others = self.pending(), [self.pending() for _ in range(3)]
        with patch('celery.app.task.Task.apply_async', side_effect=ConnectionError), \
                self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(f'/api/v1/verification/queue/{v.pk}/', {'status': 'passed'}, format='json')
            self.assertEqual((r.status_code, self.notices()), (200, 1), r.content)
            r = self.client.post('/api/v1/verification/bulk-reject/',
                                 {'verification_ids': [str(o.pk) for o in others], 'notes': 'x'}, format='json')
        self.assertEqual((r.status_code, r.data, self.notices()), (200, {'rejected': 3}, 4))

    def test_a_decision_is_not_saved_without_its_notice(self):
        v = self.pending()
        with patch('apps.verification.views.notify_verification_status_change', side_effect=RuntimeError):
            self.client.patch(f'/api/v1/verification/queue/{v.pk}/', {'status': 'passed'}, format='json')
        v.refresh_from_db()
        self.assertEqual(v.status, 'pending')


class GraphVersionTest(SimpleTestCase):
    def test_one_setting(self):
        root = pathlib.Path(settings.BASE_DIR)
        found = [str(p.relative_to(root)) for p in (root / 'apps').rglob('*.py')
                 if re.search(r'graph\.facebook\.com/v\d', p.read_text(encoding='utf8'))]
        self.assertEqual(found, [])

    def test_the_default_is_a_supported_version(self):
        source = (pathlib.Path(settings.BASE_DIR) / 'config/settings/base.py').read_text(encoding='utf8')
        version = int(re.search(r"graph\.facebook\.com/v(\d+)\.0'", source).group(1))
        self.assertGreaterEqual(version, 25)
