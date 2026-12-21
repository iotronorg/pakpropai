"""
QA engagement 2026-12-15, billing review: paid plans were granted or kept without payment.

- QA-BE-010: Stripe subscription events granted the plan whatever the status (incomplete, unpaid, canceled,
  incomplete_expired, paused); an org whose payment never went through kept the paid limits.
- QA-BE-011: checkout.session.completed started the plan for sessions still unpaid (bank debits).
- QA-BE-012: a Safepay / bSecure month never ended.
- QA-BE-013: the plan came from checkout metadata, not the subscription's price (Customer Portal changes were
  ignored), and an older subscription ending downgraded an org paying for a newer one.
"""
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import manual as B
from apps.billing.gateway import activate_from_order
from apps.billing.models import OrgSubscription
from apps.billing.stripe_service import StripeService
from tests.factories import make_developer

PRICES = dict(STRIPE_PRICE_BASIC='price_basic', STRIPE_PRICE_PROFESSIONAL='price_pro',
              STRIPE_PRICE_ENTERPRISE='price_ent')


def _sub(org, status, sub_id='sub_new', plan='professional', price=None):
    items = {'data': [{'price': {'id': price}}]} if price else {'data': []}
    return {'id': sub_id, 'customer': 'cus_1', 'status': status, 'items': items,
            'metadata': {'org_id': str(org.pk), 'plan': plan}, 'current_period_end': None,
            'cancel_at_period_end': False}


@override_settings(**PRICES)
@patch('apps.whatsapp.tasks.provision_organization_live.delay')
class StripeStatusTest(TestCase):                                               # QA-BE-010, QA-BE-013
    def setUp(self):
        _, self.org = make_developer()

    def plan(self):
        self.org.refresh_from_db()
        return self.org.plan

    def test_incomplete_subscription_does_not_grant_the_plan(self, _):
        StripeService.handle_subscription_updated(_sub(self.org, 'incomplete'))
        self.assertEqual(self.plan(), 'trial')
        self.assertEqual(OrgSubscription.objects.get(organization=self.org).status, 'incomplete')

    def test_active_grants_and_ended_states_return_to_trial(self, _):
        for ended in ('incomplete_expired', 'unpaid', 'canceled', 'paused'):
            StripeService.handle_subscription_updated(_sub(self.org, 'active'))
            self.assertEqual(self.plan(), 'professional', ended)
            StripeService.handle_subscription_updated(_sub(self.org, ended))
            self.assertEqual(self.plan(), 'trial', ended)

    def test_past_due_keeps_the_plan_while_stripe_retries(self, _):
        StripeService.handle_subscription_updated(_sub(self.org, 'active'))
        StripeService.handle_subscription_updated(_sub(self.org, 'past_due'))
        self.assertEqual(self.plan(), 'professional')
        self.assertEqual(OrgSubscription.objects.get(organization=self.org).status, 'past_due')

    def test_plan_follows_the_price_after_a_portal_change(self, _):
        StripeService.handle_subscription_updated(_sub(self.org, 'active', plan='enterprise', price='price_basic'))
        self.assertEqual(self.plan(), 'basic')

    def test_older_subscription_ending_leaves_the_current_one(self, _):
        StripeService.handle_subscription_updated(_sub(self.org, 'active', sub_id='sub_new'))
        StripeService.handle_subscription_updated(_sub(self.org, 'incomplete_expired', sub_id='sub_old'))
        StripeService.handle_subscription_deleted(_sub(self.org, 'canceled', sub_id='sub_old'))
        self.assertEqual(self.plan(), 'professional')
        StripeService.handle_subscription_deleted(_sub(self.org, 'canceled', sub_id='sub_new'))
        self.assertEqual(self.plan(), 'trial')


@override_settings(**PRICES)
@patch('apps.whatsapp.tasks.provision_organization_live.delay')
class StripeCheckoutPaymentTest(TestCase):                                      # QA-BE-011
    def setUp(self):
        _, self.org = make_developer()

    def session(self, payment_status):
        return {'metadata': {'org_id': str(self.org.pk), 'plan': 'basic'}, 'subscription': 'sub_1',
                'customer': 'cus_1', 'payment_status': payment_status}

    def test_unpaid_session_waits(self, _):
        StripeService.handle_checkout_completed(self.session('unpaid'))
        self.org.refresh_from_db()
        self.assertEqual(self.org.plan, 'trial')

    def test_paid_and_free_sessions_start_the_plan(self, _):
        for status in ('paid', 'no_payment_required'):
            StripeService.handle_checkout_completed(self.session(status))
            self.org.refresh_from_db()
            self.assertEqual(self.org.plan, 'basic', status)

    def test_async_payment_succeeded_event_is_handled(self, _):
        event = MagicMock(id='evt_async_1', type='checkout.session.async_payment_succeeded')
        event.data.object = self.session('paid')
        with patch('apps.billing.stripe_service.StripeService.construct_webhook_event', return_value=event):
            r = APIClient().post(reverse('stripe-webhook'), data=b'{}', content_type='application/json',
                                 HTTP_STRIPE_SIGNATURE='t=1,v1=x')
        self.assertEqual(r.status_code, 200)
        self.org.refresh_from_db()
        self.assertEqual(self.org.plan, 'basic')


@patch('apps.whatsapp.tasks.provision_organization_live.delay')
class GatewayMonthTest(TestCase):                                               # QA-BE-012
    def setUp(self):
        _, self.org = make_developer()

    def order(self, plan='basic'):
        return f'billing-{self.org.pk}-{plan}-0123abcd'

    def end(self):
        return OrgSubscription.objects.get(organization=self.org).current_period_end

    def test_a_payment_buys_one_month_that_then_lapses(self, _):
        self.assertTrue(activate_from_order(self.order()))
        end = self.end()
        self.assertIsNotNone(end)
        self.assertAlmostEqual((end - timezone.now()).days, 30, delta=2)
        self.assertEqual(B.expire_manual_plans(now=end + timedelta(days=30)), 1)
        self.org.refresh_from_db()
        self.assertEqual(self.org.plan, 'trial')

    def test_paying_early_adds_a_month_to_the_end(self, _):
        activate_from_order(self.order())
        first = self.end()
        activate_from_order(self.order())
        self.assertAlmostEqual((self.end() - first).days, 30, delta=2)


class DealLockRaceTest(TestCase):                                               # QA-BE-014
    """Two deliveries for one payment (Stripe sends the session and the payment intent) start the lock once."""

    def setUp(self):
        from tests.factories import make_deal, make_org, make_property, make_user
        org = make_org(name='Race Realty', country='AE')
        self.deal = make_deal(buyer=make_user(phone='+971509990001', role='client'),
                              prop=make_property(org=org, title='Race Villa'),
                              token_amount=500, currency='AED', payment_gateway='stripe')

    def other_delivery_locks_first(self):
        """A copy read before the other delivery locked the deal: still INITIATED in memory."""
        from apps.escrow.models import EscrowDeal
        stale = EscrowDeal.objects.select_related('property__organization', 'property__owner', 'buyer').get(pk=self.deal.pk)
        EscrowDeal.objects.get(pk=self.deal.pk).activate_lock()                 # the other delivery
        started = EscrowDeal.objects.get(pk=self.deal.pk).lock_started_at
        return stale, started

    def test_claim_lock_is_won_once(self):
        stale, _ = self.other_delivery_locks_first()
        self.assertEqual(stale.status, 'initiated')
        self.assertFalse(stale.claim_lock())

    @override_settings(STRIPE_SECRET_KEY='sk_test_fake', STRIPE_DEAL_LOCK_WEBHOOK_SECRET='whsec_test_fake')
    def test_second_stripe_delivery_neither_restarts_the_lock_nor_messages_again(self):
        from apps.escrow.models import EscrowDeal
        stale, started = self.other_delivery_locks_first()
        event = {'type': 'payment_intent.succeeded',
                 'data': {'object': {'id': 'pi_1', 'metadata': {'order_id': str(self.deal.pk)}, 'amount': 50000}}}
        lookup = MagicMock()
        lookup.get.return_value = stale
        with patch('stripe.Webhook.construct_event', return_value=event), \
             patch.object(EscrowDeal.objects, 'select_related', return_value=lookup), \
             patch('apps.escrow.views._notify_buyer_lock_active') as buyer, \
             patch('apps.escrow.views._notify_seller_deal_locked') as seller:
            r = APIClient().post(reverse('webhook-stripe-deal-lock'), data=b'{}', content_type='application/json',
                                 HTTP_STRIPE_SIGNATURE='t=1,v1=x')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data['activated'])
        buyer.assert_not_called()
        seller.assert_not_called()
        self.assertEqual(EscrowDeal.objects.get(pk=self.deal.pk).lock_started_at, started)
