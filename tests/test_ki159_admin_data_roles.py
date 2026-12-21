"""KI-159 (owner 2026-12-14): which platform roles read the organizations' leads, chats, viewings and deals.

Any ``role='admin'`` account could, whatever its platform role or none. Changes need ``admin.orgs.write``.
"""
import uuid
from datetime import timedelta
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.enquiries.models import Enquiry
from apps.enquiries.services import recipients, responder_q
from apps.leads.models import Appointment, LeadActivity
from apps.whatsapp.control import actionable_sessions
from apps.whatsapp.history import record
from apps.whatsapp.models import WhatsAppSession
from tests.factories import (make_agent, make_deal, make_developer, make_lead, make_membership, make_property,
                             make_user)
from tests.test_runtime import LOCMEM

V1 = '/api/v1'
ROLES = ('super_admin', 'ops_admin', 'ai_admin', 'compliance_admin', 'billing_admin', 'support_admin', None)
LEADS = {'super_admin', 'ops_admin', 'compliance_admin', 'billing_admin', 'support_admin'}
CHATS = {'super_admin', 'ops_admin', 'support_admin'}
DEALS = WRITE = {'super_admin', 'ops_admin'}
TEXT = 'my last offer is 40m'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=LOCMEM)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer()
        self.agent_user, self.agent = make_agent(org=self.org, is_active=True)
        self.person = make_user(phone='+923001112244', name='Sara Khan')
        self.lead = make_lead(self.person, self.org, assigned_agent=self.agent)
        self.chat = WhatsAppSession.objects.create(phone='923001112244', user=self.person, organization=self.org)
        record(self.chat, direction='inbound', body=TEXT, wa_message_id=uuid.uuid4().hex)
        self.visit = Appointment.objects.create(lead=self.lead, agent=self.agent,
                                                scheduled_at=timezone.now() + timedelta(days=2))
        self.admins = {r: make_user(role='admin', platform_role=r) for r in ROLES}

    def check(self, path, allowed, method='get', body=None, **params):
        """Allowed roles are not refused; the others get 403."""
        for role, user in self.admins.items():
            with self.subTest(path=path, method=method, role=role):
                cache.clear()
                c = api(user)
                r = c.get(f'{V1}/{path}', params) if method == 'get' else getattr(c, method)(
                    f'{V1}/{path}', body or {}, format='json')
                if role not in allowed:
                    self.assertEqual(r.status_code, 403)
                elif method == 'get':
                    self.assertEqual(r.status_code, 200)
                else:
                    self.assertNotIn(r.status_code, (401, 403, 404, 405, 500))


class LeadTest(Base):
    def test_who_reads_leads(self):
        for path in ('leads/', 'leads/stats/', 'leads/activities/', f'leads/{self.lead.pk}/',
                     f'leads/{self.lead.pk}/activities/', f'leads/{self.lead.pk}/client-context/',
                     f'leads/{self.lead.pk}/listings/', 'leads/tasks/', 'leads/offers/', 'leads/duplicates/'):
            self.check(path, LEADS)
        for path in ('leads/contacts/', f'leads/contacts/{self.person.pk}/', 'leads/pipeline/stages/',
                     'leads/pipeline/board/', 'leads/assignment/rules/', 'leads/assignment/team/'):
            self.check(path, LEADS, organization=str(self.org.pk))

    def test_what_was_said_follows_the_inbox_roles(self):
        self.check(f'leads/{self.lead.pk}/messages/', CHATS)
        self.check(f'leads/{self.lead.pk}/conversations/', CHATS)
        self.check(f'leads/contacts/{self.person.pk}/messages/', CHATS, organization=str(self.org.pk))
        with patch('apps.ai.llm.complete', side_effect=RuntimeError):
            self.check(f'leads/{self.lead.pk}/suggest-replies/', CHATS, 'post')

    def test_no_chat_text_or_state_on_a_lead_for_those_who_do_not_read_chats(self):
        for role in LEADS:
            with self.subTest(role=role):
                c = api(self.admins[role])
                row = c.get(f'{V1}/leads/').json()['results'][0]
                one = c.get(f'{V1}/leads/{self.lead.pk}/').json()
                self.assertEqual(row['last_message_preview'], TEXT if role in CHATS else None)
                self.assertEqual(one['conversation'] is not None, role in CHATS)
                self.assertEqual(one['permissions']['can_edit'], role in WRITE)

    def test_who_changes_leads(self):
        one = f'leads/{self.lead.pk}/'
        org = str(self.org.pk)
        self.check(one, WRITE, 'patch', {'notes': 'x'})
        self.check(f'{one}assign/', WRITE, 'post', {'agent_id': self.agent.pk})
        self.check(f'{one}activities/', WRITE, 'post', {'action': 'note', 'notes': 'x'})
        self.check(f'{one}send-message/', WRITE, 'post')
        self.check(f'leads/contacts/{self.person.pk}/?organization={org}', WRITE, 'patch', {'tags': ['vip']})
        self.check('leads/bulk-assign/', WRITE, 'post', {'lead_ids': [str(self.lead.pk)], 'agent_id': self.agent.pk})
        self.check(f'leads/assignment/rules/?organization={org}', WRITE, 'patch', {})
        self.check('leads/tasks/', WRITE, 'post')
        self.check('leads/offers/', WRITE, 'post')

    def test_a_membership_does_not_widen_an_admin_account(self):
        admin = self.admins['ai_admin']
        make_membership(admin, self.org, role='owner')
        self.assertEqual(api(admin, self.org).get(f'{V1}/leads/').status_code, 403)
        self.assertEqual(api(admin, self.org).get(f'{V1}/inbox/').status_code, 403)

    def test_listings_matched_to_a_lead(self):
        for role, user in self.admins.items():
            with self.subTest(role=role):
                r = api(user).get(f'{V1}/properties/recommended/', {'lead': str(self.lead.pk)})
                self.assertEqual(r.status_code, 200 if role in LEADS else 404)


class ChatTest(Base):
    def test_who_reads_chats(self):
        for path in ('inbox/', f'inbox/whatsapp/{self.chat.pk}/', f'inbox/whatsapp/{self.chat.pk}/presence/',
                     'whatsapp/history/', f'whatsapp/history/{self.chat.pk}/', 'voice/calls/'):
            self.check(path, CHATS)
        self.check(f'inbox/whatsapp/{self.chat.pk}/read/', CHATS, 'post')

    def test_global_search(self):
        for role, user in self.admins.items():
            with self.subTest(role=role):
                found = api(user).get(f'{V1}/search/global/', {'q': 'Sara'}).json()['results']
                self.assertEqual((bool(found['leads']), bool(found['conversations'])), (role in LEADS, role in CHATS))

    def test_support_takes_the_platform_number_only(self):
        own = WhatsAppSession.objects.create(phone='923001112255')
        for role, user in self.admins.items():
            with self.subTest(role=role):
                want = {self.chat, own} if role in WRITE else {own} if role in CHATS else set()
                self.assertEqual(set(actionable_sessions(user)), want)
        url = f'{V1}/whatsapp/sessions/%s/take-control/'
        support = api(self.admins['support_admin'])
        self.assertEqual(support.post(url % self.chat.pk, {}, format='json').status_code, 404)
        self.assertEqual(support.post(url % own.pk, {}, format='json').status_code, 200)

    def test_live_rooms(self):
        from apps.voice.consumers import VoiceAgentRoomConsumer
        from apps.whatsapp.consumers import AgentRoomConsumer
        for role, user in self.admins.items():
            with self.subTest(role=role):
                org = str(self.org.pk)
                self.assertEqual(async_to_sync(AgentRoomConsumer()._is_allowed)(user, org), role in CHATS)
                self.assertEqual(async_to_sync(VoiceAgentRoomConsumer()._user_in_org)(user, org), role in CHATS)

    def test_support_cannot_send_into_an_organizations_chat_from_the_live_room(self):
        from unittest.mock import AsyncMock
        from apps.whatsapp.consumers import AgentRoomConsumer
        room = AgentRoomConsumer()
        room.user, room.send, room._send_whatsapp = self.admins['support_admin'], AsyncMock(), AsyncMock()
        async_to_sync(room._handle_send)({'session_id': str(self.chat.pk), 'body': 'hi'})
        room._send_whatsapp.assert_not_awaited()

    def test_enquiries_to_the_platform(self):
        e = Enquiry.objects.create(user=self.person, kind=Enquiry.Kind.PLATFORM, subject='Help',
                                   consented_at=timezone.now(), last_message_at=timezone.now())
        told = {u.platform_role for u in recipients(e)}
        self.assertEqual(told, CHATS)
        for role, user in self.admins.items():
            with self.subTest(role=role):
                self.assertEqual(Enquiry.objects.filter(responder_q(user), pk=e.pk).exists(), role in CHATS)


class ViewingTest(Base):
    def test_who_reads_and_changes_viewings(self):
        self.check('leads/appointments/', CHATS)
        self.check(f'leads/appointments/{self.visit.pk}/', CHATS)
        self.check('availability/', CHATS, agent=self.agent.pk)
        self.check(f'availability/?agent={self.agent.pk}', WRITE, 'put', {'rules': []})
        self.check(f'leads/appointments/{self.visit.pk}/', WRITE, 'patch', {'notes': 'x'})


class DealTest(Base):
    def setUp(self):
        super().setUp()
        self.deal = make_deal(self.person, make_property(organization=self.org), agent=self.agent)

    def test_who_reads_deals_and_payments(self):
        self.check('deals/', DEALS)
        self.check('payments/', DEALS)
        for role, user in self.admins.items():
            with self.subTest(role=role):
                r = api(user).get(f'{V1}/deals/lock/{self.deal.pk}/')
                self.assertEqual(r.status_code, 200 if role in DEALS else 404)

    def test_who_acts_on_deals(self):
        one = f'deals/lock/{self.deal.pk}/'
        self.check(f'{one}seller-confirm/', DEALS, 'post')
        for step in ('confirm', 'cancel', 'release', 'dispute'):
            self.check(one + f'{step}/', DEALS, 'patch')

    def test_the_buyer_still_sees_their_own(self):
        self.assertEqual(api(self.person).get(f'{V1}/deals/lock/{self.deal.pk}/').status_code, 200)


class OrganizationSideTest(Base):
    """Nothing changes for organizations."""

    def test_owner_and_agent(self):
        for user in (self.owner, self.agent_user):
            c = api(user, self.org)
            for path in ('leads/', f'leads/{self.lead.pk}/messages/', 'inbox/', 'leads/appointments/', 'leads/tasks/',
                         'leads/offers/', 'leads/contacts/'):
                with self.subTest(user=user.role, path=path):
                    self.assertEqual(c.get(f'{V1}/{path}').status_code, 200)
            self.assertEqual(c.get(f'{V1}/leads/').json()['results'][0]['last_message_preview'], TEXT)
            r = c.post(f'{V1}/leads/{self.lead.pk}/activities/', {'action': 'note', 'notes': 'x'}, format='json')
            self.assertEqual(r.status_code, 201)
        self.assertEqual(LeadActivity.objects.filter(lead=self.lead, notes='x').count(), 2)
