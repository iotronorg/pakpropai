"""T-5107 (owner 2026-11-30): Stripe in AE/GB/US/CA at the market's price; PK pays by invoice."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import manual as B
from apps.billing.gateway import BillingGatewayDispatcher
from apps.billing.models import ManualInvoice, OrgSubscription
from tests.factories import make_developer


def cfg(values):
    return lambda key, default='': values.get(key, default)


class RoutingTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()

    def org_in(self, country):
        self.org.country, self.org.market_id = country, None
        self.org.save()
        self.org.refresh_from_db()
        return self.org

    def test_gateway_by_market(self):
        self.assertEqual(B.gateway_for(self.org_in('PK'), 'stripe'), 'manual')
        self.assertEqual(B.gateway_for(self.org_in('PK'), 'safepay'), 'safepay')
        for cc in ('AE', 'GB', 'US', 'CA'):
            self.assertEqual(B.gateway_for(self.org_in(cc), 'manual'), 'stripe', cc)

    def test_stripe_uses_the_market_currency_price(self):
        org = self.org_in('GB')
        values = {'stripe_secret_key': 'sk_test', 'stripe_price_basic_gbp': 'price_gbp', 'stripe_price_basic': 'price_usd'}
        session = MagicMock(url='https://checkout.stripe.test/x')
        with patch('apps.billing.gateway._cfg', side_effect=cfg(values)), \
             patch('stripe.Customer.create', return_value=MagicMock(id='cus_1')), \
             patch('stripe.checkout.Session.create', return_value=session) as create:
            url = BillingGatewayDispatcher.create_checkout(org, 'basic', 'https://s', 'https://c')
        self.assertEqual(url, session.url)
        self.assertEqual(create.call_args.kwargs['line_items'][0]['price'], 'price_gbp')
        with patch('apps.billing.gateway._cfg', side_effect=cfg({'stripe_secret_key': 'sk'})):
            with self.assertRaisesMessage(ValueError, 'stripe_price_basic_gbp'):
                BillingGatewayDispatcher.create_checkout(org, 'basic', 's', 'c')

    def test_pk_checkout_answers_with_invoice_terms(self):
        self.org_in('PK')
        c = APIClient()
        c.force_authenticate(self.dev)
        with patch('apps.billing.views._safe_origin', return_value='https://app.example'):
            r = c.post(reverse('billing-checkout'), {'plan': 'basic'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['manual'], r.data['currency'], r.data['checkout_url']), (True, 'PKR', None))
        # UX-J11: the catalogue's price, or none while it is to be announced (never a placeholder)
        self.assertIsNone(r.data['amount'])
        with override_settings(PLAN_PRICES={'professional': {'PKR': 40000}}), \
             patch('apps.billing.views._safe_origin', return_value='https://app.example'):
            r = c.post(reverse('billing-checkout'), {'plan': 'professional'}, format='json')
        self.assertEqual(r.data['amount'], 40000)


class InvoiceTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()

    def record(self, ref='TRX-1', months=1, **kw):
        return B.record_invoice(self.org, plan=kw.pop('plan', 'professional'), amount=Decimal('40000'),
                                currency='PKR', reference=ref, months=months, **kw)

    def test_invoice_activates_and_extends_the_plan(self):
        first = self.record()
        self.org.refresh_from_db()
        sub = OrgSubscription.objects.get(organization=self.org)
        self.assertEqual((self.org.plan, sub.status), ('professional', 'active'))
        second = self.record('TRX-2', months=2)
        self.assertEqual(second.period_start, first.period_end)            # continues the paid period
        with self.assertRaises(Exception):
            self.record('TRX-2')                                            # a reference is used once

    def test_stripe_markets_cannot_be_invoiced(self):
        self.org.country, self.org.market_id = 'GB', None
        self.org.save()
        with self.assertRaises(B.InvoiceError):
            self.record()

    def test_expired_plans_return_to_trial_after_grace(self):
        self.record()
        OrgSubscription.objects.filter(organization=self.org).update(
            current_period_end=timezone.now() - timedelta(days=3))
        self.assertEqual(B.expire_manual_plans(), 0)                       # within the grace days
        OrgSubscription.objects.filter(organization=self.org).update(
            current_period_end=timezone.now() - timedelta(days=8))
        self.assertEqual(B.expire_manual_plans(), 1)
        self.org.refresh_from_db()
        self.assertEqual(self.org.plan, 'trial')
        self.assertEqual(ManualInvoice.objects.count(), 1)

    def test_stripe_subscriptions_are_not_expired_here(self):
        sub, _ = OrgSubscription.objects.get_or_create(organization=self.org)
        OrgSubscription.objects.filter(pk=sub.pk).update(plan='basic', status='active', stripe_subscription_id='sub_1',
                                                         current_period_end=timezone.now() - timedelta(days=30))
        self.assertEqual(B.expire_manual_plans(), 0)
