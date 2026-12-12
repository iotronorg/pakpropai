"""
KI-157: a paid Safepay / bSecure plan is not lost when activation fails or the cached order is gone.
KI-110: every payment, verification and voice callback is counted by outcome.
"""
import hashlib
import hmac
import json
import uuid
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from prometheus_client import REGISTRY
from rest_framework.test import APIClient

from apps.billing.gateway import _store_pending
from apps.billing.models import OrgSubscription, WebhookEvent
from apps.escrow.models import EscrowDeal
from apps.payments.models import Payment
from tests.factories import make_client, make_deal, make_developer, make_property
from tests.test_runtime import LOCMEM

SECRET = 'whsec-test'
B, P, V = '/api/v1/billing/webhook/', '/api/v1/payments/webhook/', '/api/v1/verification/webhook/'


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer()
        self.org.plan = 'trial'
        self.org.save()
        self.api = APIClient(raise_request_exception=False)

    def send(self, url, payload, header, secret=SECRET):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.api.post(url, body, content_type='application/json', **{header: sig})

    def counted(self, gateway, result, call, status=200, times=1):
        labels = {'gateway': gateway, 'result': result}
        total = lambda: sum(s.value for m in REGISTRY.collect() for s in m.samples           # noqa: E731
                            if s.name == 'realtron_webhook_events_total' and s.labels['gateway'] == gateway)
        one = lambda: REGISTRY.get_sample_value('realtron_webhook_events_total', labels) or 0  # noqa: E731
        before = one(), total()
        r = call()
        self.assertEqual(r.status_code, status, r.content)
        self.assertEqual((one() - before[0], total() - before[1]), (times, times), result)     # and nothing else
        return r


@override_settings(CACHES=LOCMEM)
class PaidPlanTest(Base):
    GATEWAYS = (('safepay', 'HTTP_X_SFPY_SIGNATURE',
                 lambda o: {'event': 'payment.success', 'data': {'tracker': {'merchant_order_id': o}}}),
                ('bsecure', 'HTTP_X_BSECURE_SIGNATURE', lambda o: {'status': 'completed', 'order_ref': o}))

    def setUp(self):
        super().setUp()
        p = patch('apps.config.services.SystemConfigService.get', return_value=SECRET)
        p.start()
        self.addCleanup(p.stop)
        q = patch('apps.whatsapp.tasks.provision_organization_live.delay')
        self.provision = q.start()
        self.addCleanup(q.stop)

    def order(self, plan='professional', org_id=None):
        return f'billing-{org_id or self.org.pk}-{plan}-{uuid.uuid4().hex[:8]}'

    def plan(self):
        self.org.refresh_from_db()
        return self.org.plan

    def test_a_failed_activation_runs_again_on_the_next_delivery(self):
        for gateway, header, body in self.GATEWAYS:
            with self.subTest(gateway):
                self.org.plan = 'trial'
                self.org.save()
                OrgSubscription.objects.filter(organization=self.org).delete()
                order = self.order()
                _store_pending(self.org, 'professional', order, gateway)
                self.provision.side_effect = ConnectionError('broker down')
                send = lambda: self.send(f'{B}{gateway}/', body(order), header)                # noqa: E731
                self.counted(gateway, 'error', send, status=500)
                self.assertEqual(self.plan(), 'trial')                    # nothing half done
                self.assertFalse(WebhookEvent.objects.filter(event_id=order).exists())
                self.provision.side_effect = None
                self.counted(gateway, 'ok', send)
                self.assertEqual(self.plan(), 'professional')
                self.counted(gateway, 'duplicate', send)

    def test_the_order_id_is_enough_when_the_cached_order_is_gone(self):
        gateway, header, body = self.GATEWAYS[0]
        self.counted(gateway, 'ok', lambda: self.send(f'{B}{gateway}/', body(self.order('basic')), header))
        self.assertEqual(self.plan(), 'basic')
        self.assertEqual(OrgSubscription.objects.get(organization=self.org).plan, 'basic')

    def test_a_paid_order_that_matches_nothing_is_reported(self):
        gateway, header, body = self.GATEWAYS[0]
        for order in (self.order(org_id=uuid.uuid4()), self.order(plan='gold'), 'billing-org123-basic'):
            with self.subTest(order):
                with self.assertLogs('apps.billing.views', 'ERROR'):
                    self.counted(gateway, 'unmatched', lambda: self.send(f'{B}{gateway}/', body(order), header))
                self.assertFalse(WebhookEvent.objects.filter(event_id=order).exists())
        self.assertEqual(self.plan(), 'trial')

    def test_refused(self):
        for gateway, header, body in self.GATEWAYS:
            url, payload = f'{B}{gateway}/', body(self.order())
            self.counted(gateway, 'invalid_sig', lambda: self.send(url, payload, header, 'wrong'), status=400)
            self.counted(gateway, 'invalid_sig', lambda: self.api.post(url, payload, format='json'), status=400)
            with patch('apps.config.services.SystemConfigService.get', return_value=''):
                self.counted(gateway, 'unconfigured', lambda: self.send(url, payload, header), status=400)
        self.counted('stripe', 'invalid_sig', lambda: self.api.post(f'{B}stripe/', {}, format='json'), status=400)
        with patch('apps.config.services.SystemConfigService.get', return_value=''):
            self.counted('stripe', 'unconfigured', lambda: self.api.post(f'{B}stripe/', {}, format='json'), status=400)
        self.assertEqual(self.plan(), 'trial')


@override_settings(CACHES=LOCMEM, SAFEPAY_SECRET_KEY=SECRET, BSECURE_CLIENT_SECRET=SECRET,
                   STRIPE_DEAL_LOCK_WEBHOOK_SECRET=SECRET)
class DealWebhookCountTest(Base):
    ROUTES = (('safepay', 'safepay/', 'HTTP_X_SAFEPAY_SIGNATURE'),
              ('safepay', 'safepay/deal-lock/', 'HTTP_X_SAFEPAY_SIGNATURE'),
              ('bsecure', 'bsecure/', 'HTTP_X_BSECURE_SIGNATURE'),
              ('bsecure', 'bsecure/deal-lock/', 'HTTP_X_BSECURE_SIGNATURE'))

    def paid(self, gateway, order):
        return ({'data': {'order_id': str(order), 'tracker': 'T1', 'status': 'paid'}} if gateway == 'safepay'
                else {'status': 'paid', 'transaction_ref': 'T1', 'order': {'order_ref': str(order)}})

    def test_every_outcome(self):
        for gateway, path, header in self.ROUTES:
            with self.subTest(path):
                deal = make_deal(buyer=make_client(), prop=make_property(org=self.org))
                Payment.objects.create(user=deal.buyer, escrow_deal=deal, gateway=gateway, amount=1)
                url, body = f'{P}{path}', self.paid(gateway, deal.pk)
                refused = 400 if 'deal-lock' in path else 200              # responses are unchanged
                self.counted(gateway, 'bad_payload', lambda: self.send(url, b'{', header), status=400)
                self.counted(gateway, 'invalid_sig', lambda: self.send(url, body, header, 'wrong'), status=refused)
                self.counted(gateway, 'unmatched', lambda: self.send(url, self.paid(gateway, uuid.uuid4()), header),
                             status=refused)
                self.counted(gateway, 'ok', lambda: self.send(url, body, header))
                self.counted(gateway, 'duplicate', lambda: self.send(url, body, header))
                EscrowDeal.objects.filter(pk=deal.pk).update(status='released')
                self.counted(gateway, 'duplicate', lambda: self.send(url, body, header))
                Payment.objects.filter(escrow_deal=deal).update(status='failed')
                EscrowDeal.objects.filter(pk=deal.pk).update(status='cancelled')
                self.counted(gateway, 'unmatched', lambda: self.send(url, body, header))

    def test_stripe_deal_lock(self):
        url = f'{P}stripe/deal-lock/'
        self.counted('stripe', 'invalid_sig',
                     lambda: self.api.post(url, {}, format='json', HTTP_STRIPE_SIGNATURE='t=1,v1=x'), status=400)
        with override_settings(STRIPE_DEAL_LOCK_WEBHOOK_SECRET=''):
            self.counted('stripe', 'unconfigured', lambda: self.api.post(url, {}, format='json'), status=400)

    def test_verification_and_voice_signatures(self):
        self.counted('onfido', 'invalid_sig', lambda: self.api.post(f'{V}onfido/', {}, format='json'), status=400)
        with override_settings(STRIPE_IDENTITY_WEBHOOK_SECRET=SECRET):
            self.counted('stripe_identity', 'invalid_sig', lambda: self.api.post(
                f'{V}stripe-identity/', {}, format='json', HTTP_STRIPE_SIGNATURE='t=1,v1=x'), status=400)
        self.counted('twilio', 'invalid_sig',
                     lambda: self.api.post('/api/v1/voice/webhook/inbound/', {'CallSid': 'CA1'}), status=403)
