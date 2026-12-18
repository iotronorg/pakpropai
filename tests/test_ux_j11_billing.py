"""UX-J11 (owner 2026-12-17): invoice requests are recorded and billing admins told; agent seats are
checked when inviting, accepting and changing a role."""
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.billing import manual as B
from apps.billing.models import InvoiceRequest
from apps.notifications.models import Notification
from apps.organizations.models import OrganizationInvite as Invite, OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_membership, make_user

MEMBERS = '/api/v1/organizations/me/members/'
MY = '/api/v1/organizations/invites/'


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class InvoiceRequestTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.org.country, self.org.market_id = 'PK', None
        self.org.save()
        self.billing = make_user(role='admin', platform_role='billing_admin')
        self.ops = make_user(role='admin', platform_role='ops_admin')

    def choose(self, plan):
        with patch('apps.billing.views._safe_origin', return_value='https://app.example'), \
             self.captureOnCommitCallbacks(execute=True):
            r = api(self.owner).post(reverse('billing-checkout'), {'plan': plan}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        return r.data

    def usage(self):
        return api(self.owner).get(reverse('billing-usage')).data

    def test_choosing_records_the_request_and_tells_billing_admins_once(self):
        data = self.choose('basic')
        self.assertEqual((data['request']['plan'], data['request']['status']), ('basic', 'open'))
        self.assertEqual(Notification.objects.filter(user=self.billing, title='Invoice requested').count(), 1)
        self.assertFalse(Notification.objects.filter(user=self.ops, title='Invoice requested').exists())
        self.choose('basic')                                            # same plan again: nothing new
        self.assertEqual(Notification.objects.filter(user=self.billing, title='Invoice requested').count(), 1)
        u = self.usage()
        self.assertEqual((u['gateway'], u['has_subscription'], u['invoice_request']['plan']), ('manual', False, 'basic'))

    def test_another_plan_replaces_it_and_admins_see_the_open_list(self):
        self.choose('basic')
        self.choose('professional')
        self.assertEqual(InvoiceRequest.objects.filter(organization=self.org, status='open').count(), 1)
        rows = api(self.billing).get(reverse('billing-admin-invoice-requests')).data
        self.assertEqual([(r['organization_name'], r['plan'], r['currency']) for r in rows],
                         [(self.org.name, 'professional', 'PKR')])
        self.assertEqual(api(self.ops).get(reverse('billing-admin-invoice-requests')).status_code, 403)
        state = api(self.billing).get(reverse('billing-admin-org', args=[self.org.pk])).data
        self.assertEqual(state['invoice_request']['plan'], 'professional')

    def test_recording_the_payment_fulfils_it(self):
        self.choose('basic')
        B.record_invoice(self.org, plan='basic', amount=Decimal('13000'), currency='PKR', reference='TRX-9')
        self.assertEqual(InvoiceRequest.objects.get(organization=self.org).status, 'fulfilled')
        self.assertIsNone(self.usage()['invoice_request'])

    def test_withdraw(self):
        self.choose('basic')
        r = api(self.owner).delete(reverse('billing-invoice-request'))
        self.assertEqual(r.status_code, 204)
        self.assertEqual(InvoiceRequest.objects.get(organization=self.org).status, 'withdrawn')
        r = api(self.owner).delete(reverse('billing-invoice-request'))
        self.assertEqual((r.status_code, r.data['error_info']['code']), (404, 'billing.no_request'))
        agent_user, _ = make_agent(org=self.org)
        self.assertEqual(api(agent_user).delete(reverse('billing-invoice-request')).status_code, 403)


class AgentSeatTest(TestCase):
    """Trial: 2 agent seats (limits.limits_for)."""

    def setUp(self):
        self.owner, self.org = make_developer()
        make_agent(org=self.org)

    def invite(self, user, role='agent'):
        return api(self.owner).post(MEMBERS, {'phone': user.phone, 'role': role}, format='json')

    def fill(self):
        make_agent(org=self.org)

    def test_invite_refused_when_seats_are_full_other_roles_still_fine(self):
        self.fill()
        r = self.invite(make_user(role='client'))
        self.assertEqual((r.status_code, r.data['error_info']['code']), (402, 'billing.agent_seats_full'))
        self.assertFalse(Invite.objects.exists())
        self.assertEqual(self.invite(make_user(role='client'), role='viewer').status_code, 201)

    def test_accept_without_a_free_seat_keeps_the_invite_open(self):
        client = make_user(role='client')
        inv = self.invite(client).data
        self.fill()                                         # the last seat went before they accepted
        r = api(client).post(f"{MY}{inv['id']}/accept/")
        self.assertEqual((r.status_code, r.data['error_info']['code']), (402, 'billing.agent_seats_full'))
        self.assertEqual(Invite.objects.get(pk=inv['id']).status, 'pending')
        self.assertFalse(M.objects.filter(user=client, organization=self.org, is_active=True).exists())

    def test_role_change_needs_a_seat_unless_they_hold_one(self):
        self.fill()
        viewer = make_user(role='client')
        m = make_membership(viewer, self.org, role='viewer')
        r = api(self.owner).patch(f'{MEMBERS}{m.pk}/', {'role': 'agent'}, format='json')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (402, 'billing.agent_seats_full'))
        agent_m = M.objects.filter(organization=self.org, role='agent').first()
        r = api(self.owner).patch(f'{MEMBERS}{agent_m.pk}/', {'role': 'freelance_agent', 'employment_type': 'freelance'},
                                  format='json')
        self.assertEqual(r.status_code, 200, r.data)
