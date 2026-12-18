"""FBG-170: billing for the workspace screens (SCR-ORG-110…112).

Membership scope on checkout/portal/invoices, `/w/{org}/billing` return URLs, manual (PK)
payments in the invoice list, and a coded 502 when Stripe fails.
"""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import manual as B
from apps.billing.models import OrgSubscription
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_membership, make_user

ORIGIN = 'https://app.example'


def cfg(values):
    return lambda key, default='': values.get(key, default)


class BillingWorkspaceTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.org.country, self.org.market_id = 'GB', None
        self.org.save()
        self.org_admin = make_user(role='client')
        make_membership(self.org_admin, self.org, role=M.Role.ORG_ADMIN)
        self.agent_user, _ = make_agent(org=self.org)

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def stripe_customer(self):
        OrgSubscription.objects.update_or_create(organization=self.org, defaults={'stripe_customer_id': 'cus_1'})

    # ── scope ──────────────────────────────────────────────────────────────
    def test_org_admin_by_membership_can_check_out(self):
        values = {'stripe_secret_key': 'sk_test', 'stripe_price_basic_gbp': 'price_gbp'}
        with patch('apps.billing.views._safe_origin', return_value=ORIGIN), \
             patch('apps.billing.gateway._cfg', side_effect=cfg(values)), \
             patch('stripe.Customer.create', return_value=MagicMock(id='cus_1')), \
             patch('stripe.checkout.Session.create', return_value=MagicMock(url='https://stripe/x')) as create:
            r = self.client_for(self.org_admin).post(reverse('billing-checkout'), {'plan': 'basic'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['checkout_url'], 'https://stripe/x')
        kw = create.call_args.kwargs
        self.assertEqual(kw['success_url'], f'{ORIGIN}/w/{self.org.pk}/billing/success?plan=basic')
        self.assertEqual(kw['cancel_url'], f'{ORIGIN}/w/{self.org.pk}/billing?checkout=cancelled')

    def test_agents_and_clients_are_refused_with_a_code(self):
        outsider = make_user(role='client')
        for user in (self.agent_user, outsider):
            c = self.client_for(user)
            for method, name in (('post', 'billing-checkout'), ('post', 'billing-portal'), ('get', 'billing-invoices')):
                r = getattr(c, method)(reverse(name), {'plan': 'basic'} if name == 'billing-checkout' else None,
                                       format='json')
                self.assertEqual(r.status_code, 403, (user.role, name))
                self.assertEqual(r.json()['error_info']['code'], 'billing.forbidden')

    def test_invalid_plan_is_coded(self):
        r = self.client_for(self.owner).post(reverse('billing-checkout'), {'plan': 'trial'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error_info']['code'], 'billing.invalid_plan')

    # ── portal ─────────────────────────────────────────────────────────────
    def test_portal_returns_to_the_workspace(self):
        self.stripe_customer()
        with patch('apps.billing.views._safe_origin', return_value=ORIGIN), \
             patch('apps.billing.gateway._cfg', side_effect=cfg({'stripe_secret_key': 'sk'})), \
             patch('stripe.billing_portal.Session.create', return_value=MagicMock(url='https://portal/x')) as create:
            r = self.client_for(self.org_admin).post(reverse('billing-portal'))
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['url'], 'https://portal/x')
        self.assertEqual(create.call_args.kwargs['return_url'], f'{ORIGIN}/w/{self.org.pk}/billing')

    def test_portal_without_subscription_is_coded(self):
        with patch('apps.billing.gateway._cfg', side_effect=cfg({'stripe_secret_key': 'sk'})):
            r = self.client_for(self.owner).post(reverse('billing-portal'))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error_info']['code'], 'billing.no_subscription')

    def test_stripe_failure_is_a_coded_502_not_a_500(self):
        self.stripe_customer()
        boom = RuntimeError('stripe down')
        with patch('apps.billing.views._safe_origin', return_value=ORIGIN), \
             patch('apps.billing.gateway._cfg', side_effect=cfg({'stripe_secret_key': 'sk'})), \
             patch('stripe.billing_portal.Session.create', side_effect=boom), \
             patch('stripe.Invoice.list', side_effect=boom):
            c = self.client_for(self.owner)
            for r in (c.post(reverse('billing-portal')), c.get(reverse('billing-invoices'))):
                self.assertEqual(r.status_code, 502)
                self.assertEqual(r.json()['error_info']['code'], 'billing.provider_error')
                self.assertNotIn('stripe down', r.content.decode())

    # ── invoices ───────────────────────────────────────────────────────────
    def test_manual_payments_are_listed(self):
        self.org.country, self.org.market_id = 'PK', None
        self.org.save()
        B.record_invoice(self.org, plan='basic', amount=Decimal('4999.50'), currency='PKR', reference='TRX-1',
                         paid_at=timezone.now() - timedelta(days=40))
        B.record_invoice(self.org, plan='professional', amount=Decimal('9000'), currency='PKR', reference='TRX-2')
        r = self.client_for(self.org_admin).get(reverse('billing-invoices'))
        self.assertEqual(r.status_code, 200, r.data)
        rows = r.data['invoices']
        self.assertEqual([x['number'] for x in rows], ['TRX-2', 'TRX-1'])
        first = rows[1]
        self.assertEqual((first['source'], first['status'], first['currency'], first['plan']),
                         ('manual', 'paid', 'PKR', 'basic'))
        self.assertEqual((first['amount_paid'], first['amount_due']), (499950, 499950))
        self.assertIsNotNone(first['period_start'])
        self.assertIsNone(first['invoice_pdf'])

    def test_stripe_and_manual_rows_are_merged_newest_first(self):
        self.stripe_customer()
        from apps.billing.models import ManualInvoice
        old = timezone.now() - timedelta(days=90)
        ManualInvoice.objects.create(organization=self.org, plan='basic', amount=10, currency='GBP', reference='OLD',
                                     period_start=old.date(), period_end=(old + timedelta(days=30)).date(), paid_at=old)
        inv = SimpleNamespace(id='in_1', number='A-1', amount_due=1500, amount_paid=1500, currency='gbp',
                              status='paid', created=int(timezone.now().timestamp()),
                              hosted_invoice_url='https://i', invoice_pdf='https://p')
        with patch('apps.billing.gateway._cfg', side_effect=cfg({'stripe_secret_key': 'sk'})), \
             patch('stripe.Invoice.list', return_value=SimpleNamespace(data=[inv])):
            r = self.client_for(self.owner).get(reverse('billing-invoices'))
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([(x['source'], x['number'], x['currency']) for x in r.data['invoices']],
                         [('stripe', 'A-1', 'GBP'), ('manual', 'OLD', 'GBP')])

    def test_other_organizations_payments_are_not_listed(self):
        other_owner, other = make_developer(org_name='Other')
        other.country, other.market_id = 'PK', None
        other.save()
        B.record_invoice(other, plan='basic', amount=Decimal('100'), currency='PKR', reference='THEIRS')
        r = self.client_for(self.owner).get(reverse('billing-invoices'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['invoices'], [])
