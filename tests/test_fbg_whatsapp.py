"""
FBG-005/006/007/012/013/014/016/017/018/025/026/042/043/044/047/059/060 — WhatsApp, inbox and
realtime gaps closed in backend session 46. Meta is always mocked.
"""
import uuid
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.leads.models import ConversationMessage as CM
from apps.organizations.models import OrganizationMembership as M
from apps.whatsapp.history import record
from apps.whatsapp.models import OrgWhatsAppConfig, WhatsAppSession
from tests.factories import make_agent, make_developer, make_lead, make_membership, make_org, make_user
from tests.test_runtime import LOCMEM

PHONE = '+923001112233'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def wa(wa_id='wamid.OK', fail=None):
    client = MagicMock()
    for name in ('send_text', 'send_interactive_buttons', 'send_template', 'send_image'):
        getattr(client, name).return_value = {'messages': [{'id': wa_id}]}
    if fail is not None:
        client.send_text.side_effect = fail
    return client


@override_settings(CACHES=LOCMEM)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.agent_user, self.agent = make_agent(org=self.org, is_active=True)
        self.person = make_user(phone=PHONE, name='Sara Khan')
        self.lead = make_lead(self.person, self.org, assigned_agent=self.agent)
        self.session = WhatsAppSession.objects.create(phone=PHONE.lstrip('+'), user=self.person, organization=self.org)

    def inbound(self, body='hi', wa_id=None):
        return record(self.session, direction='inbound', body=body, wa_message_id=wa_id or uuid.uuid4().hex)


class OwnNumber(Base):
    """Lead sends go out from the organization's own number only (never the platform's)."""
    def setUp(self):
        super().setUp()
        OrgWhatsAppConfig.objects.create(organization=self.org, phone_number_id='pnid-prime',
                                         access_token='org-tok', is_active=True)


class SendMessageTest(OwnNumber):
    url = property(lambda self: f'/api/v1/leads/{self.lead.pk}/send-message/')

    def test_window_closed_is_409_and_nothing_recorded(self):
        with patch('apps.whatsapp.client.get_wa_client', return_value=wa()) as g:
            r = api(self.owner).post(self.url, {'body': 'hello'}, format='json')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (409, 'whatsapp.window_closed'))
        g.return_value.send_text.assert_not_called()
        self.assertFalse(CM.objects.filter(direction='outbound').exists())

    def test_refused_send_is_502_and_not_recorded(self):
        from apps.whatsapp.client import WhatsAppSendFailed
        self.inbound()
        with patch('apps.whatsapp.client.get_wa_client', return_value=wa(fail=WhatsAppSendFailed('x'))):
            r = api(self.owner).post(self.url, {'body': 'hello'}, format='json')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (502, 'whatsapp.send_failed'))
        self.assertFalse(CM.objects.filter(direction='outbound').exists())

    def test_sent_once_with_idempotency_key(self):
        self.inbound()
        c = api(self.owner)
        with patch('apps.whatsapp.client.get_wa_client', return_value=wa('wamid.A')) as g:
            r1 = c.post(self.url, {'body': 'hello'}, format='json', HTTP_IDEMPOTENCY_KEY='k1')
            r2 = c.post(self.url, {'body': 'hello'}, format='json', HTTP_IDEMPOTENCY_KEY='k1')
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.json()['id'], r2.json()['id'])
        self.assertEqual(r1.json()['delivery_status'], 'sent')
        self.assertEqual(g.return_value.send_text.call_count, 1)

    def test_buttons_send_interactive(self):
        self.inbound()
        with patch('apps.whatsapp.client.get_wa_client', return_value=wa()) as g:
            r = api(self.owner).post(self.url, {'body': 'Visit Saturday?', 'buttons': ['Yes', 'No']}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        g.return_value.send_interactive_buttons.assert_called_once()


class TemplateAndListingTest(OwnNumber):
    def test_template_rules_and_delivery(self):
        url = f'/api/v1/leads/{self.lead.pk}/send-template/'
        body = {'template_name': 'follow_up_v1', 'variables': ['Sara']}
        c = api(self.owner)
        self.assertEqual(c.post(url, body, format='json').status_code, 400)                 # key required
        from apps.campaigns.campaign_manager import TemplateInfo
        approved = [TemplateInfo('follow_up_v1', 'en_US', 'UTILITY', [{'type': 'BODY', 'text': 'Hi {{1}}'}], 'Hi {{1}}'),
                    TemplateInfo('promo', 'en_US', 'MARKETING', [{'type': 'BODY', 'text': 'Sale'}], 'Sale')]
        with patch('apps.campaigns.campaign_manager.MetaTemplateFetcher.list_templates', return_value=[]):
            r = c.post(url, body, format='json', HTTP_IDEMPOTENCY_KEY='t1')
        self.assertEqual(r.json()['error_info']['code'], 'whatsapp.template_not_approved')
        with patch('apps.campaigns.campaign_manager.MetaTemplateFetcher.list_templates', return_value=approved):
            listed = c.get('/api/v1/whatsapp/templates/').json()['results']             # FBG-091: no marketing
            self.assertEqual([(t['name'], t['language'], t['value_count']) for t in listed],
                             [('follow_up_v1', 'en_US', 1)])
            r = c.post(url, {**body, 'variables': []}, format='json', HTTP_IDEMPOTENCY_KEY='t0')
            self.assertEqual(r.json()['error_info']['code'], 'whatsapp.template_values')
            r = c.post(url, {**body, 'template_name': 'promo', 'variables': []}, format='json', HTTP_IDEMPOTENCY_KEY='t2')
            self.assertEqual(r.json()['error_info']['code'], 'whatsapp.template_not_approved')
            with self.settings(WHATSAPP_AGENT_TEMPLATES=['other']):                        # the platform list narrows
                self.assertEqual(c.get('/api/v1/whatsapp/templates/').json()['results'], [])
            r = c.post(url, body, format='json', HTTP_IDEMPOTENCY_KEY='t1')
            self.assertEqual((r.status_code, r.json()['status']), (201, 'queued'), r.content)
        from apps.core.models import OutboxMessage
        box = OutboxMessage.objects.get(kind='whatsapp.template')
        from apps.whatsapp.delivery import deliver_template
        import json
        with patch('apps.whatsapp.client.get_wa_client', return_value=wa('wamid.T')):
            deliver_template(box, json.loads(box.payload))
        row = CM.objects.get(pk=r.json()['message_id'])
        self.assertEqual((row.delivery_status, row.wa_message_id), ('sent', 'wamid.T'))

    def test_listing_card_needs_the_window(self):
        from tests.factories import make_property
        prop = make_property(org=self.org, status='published')
        url = f'/api/v1/leads/{self.lead.pk}/send-listing/'
        self.assertEqual(api(self.owner).post(url, {'property_id': str(prop.pk)}, format='json').status_code, 409)
        self.inbound()
        r = api(self.owner).post(url, {'property_id': str(prop.pk), 'note': 'This one fits'}, format='json')
        self.assertEqual((r.status_code, r.json()['status']), (201, 'queued'), r.content)
        self.assertIn(prop.title, CM.objects.get(pk=r.json()['message_id']).body)


class StatusWebhookTest(Base):
    def test_ticks_move_forward_only(self):
        from apps.whatsapp.statuses import apply
        row = record(self.session, direction='outbound', body='x', wa_message_id='wamid.S', lead=self.lead)
        apply({'id': 'wamid.S', 'status': 'delivered', 'timestamp': '1700000000'})
        apply({'id': 'wamid.S', 'status': 'sent', 'timestamp': '1700000001'})
        row.refresh_from_db()
        self.assertEqual(row.delivery_status, 'delivered')
        apply({'id': 'wamid.S', 'status': 'read', 'timestamp': '1700000002'})
        row.refresh_from_db()
        self.assertEqual(row.delivery_status, 'read')
        self.assertFalse(apply({'id': 'unknown', 'status': 'read'}))


class ControlTest(Base):
    def take(self, user, **body):
        return api(user).post(f'/api/v1/whatsapp/sessions/{self.session.pk}/take-control/', body, format='json')

    def release(self, user):
        return api(user).post(f'/api/v1/whatsapp/sessions/{self.session.pk}/release-control/')

    def test_controller_releases_after_lock_lapses(self):
        r = self.take(self.agent_user)
        self.assertEqual((r.status_code, r.json()['controller']), (200, 'agent'), r.content)
        self.assertEqual(r.json()['controlled_by']['id'], str(self.agent_user.pk))
        cache.delete(f'wa:agent_lock:{self.session.pk}')                     # 3 minutes later
        r = self.release(self.agent_user)
        self.assertEqual((r.status_code, r.json()['controller']), (200, 'ai'))

    def test_manager_can_force_and_release(self):
        self.take(self.agent_user)
        manager = make_user()
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        self.assertEqual(api(manager, self.org).post(
            f'/api/v1/whatsapp/sessions/{self.session.pk}/take-control/', {}, format='json').status_code, 409)
        r = api(manager, self.org).post(f'/api/v1/whatsapp/sessions/{self.session.pk}/take-control/',
                                        {'force': True}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.release(self.owner).status_code, 200)

    def test_lead_detail_has_conversation_state(self):
        self.inbound()
        body = api(self.owner).get(f'/api/v1/leads/{self.lead.pk}/').json()
        self.assertEqual(body['conversation']['controller'], 'ai')
        self.assertTrue(body['conversation']['window_open'])
        self.assertIsNone(api(self.owner).get('/api/v1/leads/').json()['results'][0]['conversation'])

    def test_handoff_request_flags_and_notifies(self):
        from apps.notifications.models import Notification
        from apps.whatsapp.control import request_handoff_for_phone
        request_handoff_for_phone(PHONE, 'talk_to_agent', org=self.org)
        self.session.refresh_from_db()
        self.assertIsNotNone(self.session.handoff_requested_at)
        n = Notification.objects.get(user=self.agent_user, event='handoff.requested')
        self.assertEqual((n.entity_type, n.organization_id), ('whatsapp_session', self.org.pk))


class InboxTest(Base):
    def test_scope_unread_needs_reply_and_read(self):
        self.inbound('first')
        self.inbound('second')
        WhatsAppSession.objects.filter(pk=self.session.pk).update(conversation_mode='AGENT_MANAGED')
        other = WhatsAppSession.objects.create(phone='971500000000', user=make_user(), organization=make_org(name='X'))
        record(other, direction='inbound', body='not yours', wa_message_id='o1')
        body = api(self.agent_user).get('/api/v1/inbox/').json()
        rows = [r for r in body['results'] if r['kind'] == 'whatsapp']
        self.assertEqual([r['id'] for r in rows], [str(self.session.pk)])
        row = rows[0]
        self.assertEqual((row['unread_count'], row['needs_reply'], row['lead_id']), (2, True, str(self.lead.pk)))
        self.assertEqual(row['contact']['phone'], PHONE)
        self.assertEqual(row['last_message']['preview'], 'second')
        self.assertEqual(api(self.agent_user).get('/api/v1/inbox/', {'filter': 'needs_reply'}).json()['results'][0]['id'],
                         str(self.session.pk))
        api(self.agent_user).post(f'/api/v1/inbox/whatsapp/{self.session.pk}/read/')
        self.assertEqual(api(self.agent_user).get('/api/v1/inbox/').json()['results'][0]['unread_count'], 0)
        self.assertEqual(api(self.owner).get('/api/v1/inbox/').json()['results'][0]['unread_count'], 2)   # per person
        self.assertEqual(api(self.owner).get('/api/v1/inbox/', {'filter': 'nope'}).status_code, 400)

    def test_history_list_for_agent(self):                    # FBG-059: no more phone-spelling mismatch
        self.inbound()
        body = api(self.agent_user).get('/api/v1/whatsapp/history/').json()
        self.assertEqual(body['count'], 1)
        self.assertEqual(body['results'][0]['controller'], 'ai')

    def test_presence(self):
        from apps.core import presence
        presence.mark(self.session.pk, self.agent_user, 'typing')
        r = api(self.owner).get(f'/api/v1/inbox/whatsapp/{self.session.pk}/presence/').json()
        self.assertEqual(r['viewers'][0]['state'], 'typing')


class ConfigScopeTest(Base):
    def test_only_owners_and_admins_and_get_never_writes(self):
        manager = make_user()
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        self.assertEqual(api(manager, self.org).get('/api/v1/whatsapp/config/').status_code, 403)
        self.assertEqual(api(self.agent_user, self.org).get('/api/v1/whatsapp/config/').status_code, 403)
        r = api(self.owner).get('/api/v1/whatsapp/config/')
        self.assertEqual((r.status_code, r.json()['configured']), (200, False))
        self.assertFalse(OrgWhatsAppConfig.objects.filter(organization=self.org).exists())
        r = api(self.owner).patch('/api/v1/whatsapp/config/', {'ai_enabled': False}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(OrgWhatsAppConfig.objects.filter(organization=self.org).exists())


class RouterTest(Base):
    def route(self, message):
        from apps.whatsapp.router import MessageRouter
        with patch('apps.whatsapp.router.get_wa_client', return_value=wa()) as g, \
             patch('apps.ai.service.get_service_manager') as svc:
            svc.return_value.process.return_value = 'ok'
            MessageRouter.route(message, PHONE.lstrip('+'), '')
        return g.return_value, svc.return_value

    def test_stop_and_start(self):
        from apps.notifications.models import UserNotificationPreference
        WhatsAppSession.objects.filter(pk=self.session.pk).update(organization=None)
        client, svc = self.route({'id': 'm1', 'type': 'text', 'text': {'body': 'STOP'}})
        svc.process.assert_not_called()
        self.session.refresh_from_db()
        self.assertIsNotNone(self.session.opted_out_at)
        self.assertIsNotNone(self.session.last_inbound_at)
        self.assertFalse(UserNotificationPreference.objects.get(user=self.person).saved_searches)
        self.assertIn('START', client.send_text.call_args[0][1])
        self.route({'id': 'm2', 'type': 'text', 'text': {'body': 'start'}})
        self.session.refresh_from_db()
        self.assertIsNone(self.session.opted_out_at)

    def test_button_reply_reads_as_text(self):
        from apps.whatsapp.interactive import as_text
        msg = as_text({'type': 'interactive', 'interactive': {'type': 'button_reply',
                                                              'button_reply': {'id': 'confirm', 'title': 'Yes!'}}})
        self.assertEqual((msg['type'], msg['text']['body']), ('text', 'yes'))
        msg = as_text({'type': 'interactive', 'interactive': {'type': 'list_reply',
                                                              'list_reply': {'id': 's3', 'title': 'Sat 11:00'}}})
        self.assertEqual(msg['text']['body'], 'Sat 11:00')

    def test_market_greeting(self):
        from apps.markets.greetings import greeting
        text = greeting('AE', 'Gulf Homes')
        self.assertIn('Gulf Homes', text)
        self.assertIn('AI assistant', text)
        self.assertIn('مساعد', text)
        self.assertIn('Main AI assistant', greeting('PK', None, preferred='ur'))


class LinkTokenTest(Base):
    def test_exchange_once_and_scoped(self):
        from apps.users.link_tokens import make
        viewing = uuid.uuid4()
        token = make(self.person, 'viewing', viewing)
        r = APIClient().post('/api/v1/auth/link-token/exchange/', {'token': token}, format='json')
        self.assertEqual((r.status_code, r.json()['path']), (200, f'/viewings/{viewing}'), r.content)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
        self.assertEqual(c.get('/api/v1/auth/me/').status_code, 200)
        self.assertEqual(c.get('/api/v1/leads/').status_code, 401)
        again = APIClient().post('/api/v1/auth/link-token/exchange/', {'token': token}, format='json')
        self.assertEqual(again.json()['error_info']['code'], 'link_token.used')
        staff = APIClient().post('/api/v1/auth/link-token/exchange/',
                                 {'token': make(self.owner, 'viewing', viewing)}, format='json')
        self.assertEqual(staff.status_code, 400)                    # team accounts sign in normally


class ContextAndNotificationTest(Base):
    def test_client_context(self):
        from apps.conversations.models import Conversation, ConversationState
        from django.utils import timezone
        conv = Conversation.objects.create(key='k1', channel='whatsapp', user=self.person, organization=self.org,
                                           market_code='PK', language='ur', last_message_at=timezone.now())
        ConversationState.objects.create(conversation=conv, active_criteria={'city': 'Lahore', 'budget_max': 9,
                                                                             'free_text': 'secret'})
        body = api(self.owner).get(f'/api/v1/leads/{self.lead.pk}/client-context/').json()
        self.assertEqual(body['criteria'], {'city': 'Lahore', 'budget_max': 9})
        self.assertEqual(body['language'], 'ur')

    def test_notification_fields_and_realtime(self):
        from apps.notifications.services import notify_user
        with patch('apps.core.realtime._send') as send, self.captureOnCommitCallbacks(execute=True):
            notify_user(self.agent_user, 'New lead', 'x', send_whatsapp=False, event='lead.assigned',
                        path=f'/leads/{self.lead.pk}', entity=('lead', self.lead.pk), organization=self.org)
        item = api(self.agent_user).get('/api/v1/notifications/').json()
        item = (item['results'] if isinstance(item, dict) else item)[0]
        self.assertEqual((item['event'], item['entity'], item['organization_id']),
                         ('lead.assigned', {'type': 'lead', 'id': str(self.lead.pk)}, str(self.org.pk)))
        group, msg = send.call_args[0]
        self.assertEqual((group, msg['event']['type']), (f'user_{self.agent_user.pk}', 'notification.created'))

    def test_inbound_emits_realtime(self):
        from apps.whatsapp.router import MessageRouter
        with patch('apps.core.realtime._send') as send, self.captureOnCommitCallbacks(execute=True):
            MessageRouter._log_inbound({'id': 'r1'}, self.session, 'hello there', 'text')
        kinds = [c[0][1]['event']['type'] for c in send.call_args_list]
        self.assertIn('message.inbound', kinds)
        msg = next(c[0][1] for c in send.call_args_list if c[0][1]['event']['type'] == 'message.inbound')
        self.assertEqual(msg['users'], [str(self.agent_user.pk)])
        self.assertTrue(msg['staff'])
