"""
Owner decision 2026-12-09: the platform WhatsApp number is a concierge, not an agency.

- No property menu, no property tools, no lead from a platform chat.
- A listing reference is relayed to its lister only after YES (agencies with their own
  confirmed number are pointed to instead).
- "Talk to a person" goes to platform staff; agencies never see platform chats.
- One WhatsApp session per person and number.
- connect_to_agent picks only the organization's own agents.
"""
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.ai import platform_concierge as C
from apps.ai._tools_context import set_context
from apps.ai.models import PendingAction
from apps.enquiries.models import Enquiry
from apps.leads.models import Lead
from apps.whatsapp.models import OrgWhatsAppConfig, WhatsAppSession
from apps.whatsapp.router import MessageRouter
from tests.factories import make_agent, make_client, make_lead, make_live_property, make_org, make_user

PHONE = '923001230077'


def _route(message, phone_number_id=''):
    """One inbound message; returns the texts sent back."""
    with patch('apps.whatsapp.router.get_wa_client') as client:
        client.return_value.send_text.return_value = {'messages': [{'id': 'out'}]}
        MessageRouter.route({'id': f'in-{timezone.now().timestamp()}', **message}, PHONE, phone_number_id)
        return [c.args[1] for c in client.return_value.send_text.call_args_list]


def _text(body, phone_number_id=''):
    return _route({'type': 'text', 'text': {'body': body}}, phone_number_id)


def _org_with_number(name='Agency A', pnid='pn-a'):
    org = make_org(name=name, wa_phone_number_id=pnid)
    OrgWhatsAppConfig.objects.create(organization=org, phone_number_id=pnid, display_phone='+971501112233',
                                     access_token='tok', is_active=True)
    return org


class PlatformGreetingTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)

    def test_greeting_is_the_concierge_not_the_property_menu(self):
        reply = _text('hi')[0]
        self.assertIn('RealTron', reply)
        self.assertIn('reference number', reply)
        self.assertNotIn('Property Search', reply)
        self.assertNotIn('Tax Advice', reply)

    def test_menu_command_shows_the_concierge(self):
        reply = _text('menu')[0]
        self.assertIn('platform', reply)
        self.assertNotIn('Property search', reply)

    def test_no_lead_from_a_platform_chat(self):
        _text('hi')
        _text('I want a 3 bed flat in Dubai')
        self.assertFalse(Lead.objects.filter(user=self.user).exists())


class PlatformModelTurnTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)

    def test_model_gets_only_concierge_tools_and_prompt(self):
        from apps.ai.llm import LLMResult
        result = LLMResult(text='Visit our website to browse.', provider='gemini', model='m', prompt=None)
        with patch('apps.ai.llm.any_configured', return_value=True), \
                patch('apps.ai.llm.chat', return_value=result) as chat:
            reply = _text('show me 3 bed flats in Dubai')[0]
        self.assertEqual(reply, 'Visit our website to browse.')
        tools = {t.name for t in chat.call_args.args[2]}
        self.assertEqual(tools, {'create_enquiry', 'ask_platform_support'})
        self.assertEqual(chat.call_args.args[3].prompt.name, 'platform.system')
        self.assertIn('Never search, suggest', chat.call_args.args[3].text)

    def test_connect_to_agent_refuses_on_the_platform(self):
        from apps.ai.tools import connect_to_agent
        set_context(self.user, PHONE, org=None)
        result = connect_to_agent.__wrapped__(city='Lahore')
        self.assertFalse(result['found'])


class ListingReferenceTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)

    def test_private_owner_listing_is_relayed_after_yes(self):
        owner = make_client()
        p = make_live_property(owner=owner, title='Sunny flat')
        reply = _text(f'Hi, I am interested in listing {p.ref_no}.')[0]
        self.assertIn('Reply *YES*', reply)
        self.assertIn('shared with the lister', reply)
        self.assertFalse(Enquiry.objects.exists())                      # nothing before consent
        self.assertEqual(PendingAction.objects.get().tool, 'create_enquiry')
        _text('yes')
        e = Enquiry.objects.get()
        self.assertEqual((e.listing_id, e.kind, e.responder_id), (p.pk, Enquiry.Kind.OWNER, owner.pk))

    def test_no_means_nothing_is_sent(self):
        p = make_live_property(owner=make_client())
        _text(f'about {p.ref_no}')
        _text('no')
        self.assertFalse(Enquiry.objects.exists())

    def test_agency_with_its_own_number_is_pointed_to(self):
        org = _org_with_number()
        p = make_live_property(org=org)
        reply = _text(f'Hi, I am interested in listing {p.ref_no}.')[0]
        self.assertIn('+971501112233', reply)
        self.assertIn('Agency A', reply)
        self.assertFalse(PendingAction.objects.exists())

    def test_agency_without_a_number_is_relayed_with_consent(self):
        p = make_live_property(org=make_org(name='No Number Realty'))
        reply = _text(f'listing {p.ref_no}')[0]
        self.assertIn('No Number Realty', reply)
        self.assertIn('Reply *YES*', reply)

    def test_listing_by_id(self):
        p = make_live_property(owner=make_client())
        self.assertEqual(C.listing_in(f'Hi, I am interested in listing {p.pk}.'), p)

    def test_photo_with_reference_caption_is_handled_without_download(self):
        p = make_live_property(owner=make_client())
        with patch.object(MessageRouter, '_download_media') as download:
            reply = _route({'type': 'image', 'image': {'id': 'm', 'caption': p.ref_no}})[0]
        download.assert_not_called()
        self.assertIn('Reply *YES*', reply)


class PlatformMediaTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)

    def test_photos_and_documents_are_not_read(self):
        with patch.object(MessageRouter, '_download_media') as download, \
                patch.object(MessageRouter, '_handle_image') as vision:
            image = _route({'type': 'image', 'image': {'id': 'm'}})[0]
            doc = _route({'type': 'document', 'document': {'id': 'd', 'caption': 'my fard'}})[0]
        download.assert_not_called()
        vision.assert_not_called()
        self.assertIn("can't review photos or documents", image)
        self.assertEqual(image, doc)


class PlatformSupportTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)
        self.admin = make_user(role='admin')

    def test_person_request_goes_to_platform_staff(self):
        from apps.notifications.models import Notification
        reply = _text('can I talk to a human please')[0]
        self.assertIn('support team', reply)
        s = WhatsAppSession.objects.get(phone=PHONE)
        self.assertIsNone(s.organization_id)
        self.assertIsNotNone(s.handoff_requested_at)
        self.assertTrue(Notification.objects.filter(user=self.admin).exists())
        _text('support')                                    # asked again: staff told once
        self.assertEqual(Notification.objects.filter(user=self.admin).count(), 1)

    def test_platform_chat_visible_to_admins_only(self):
        from apps.organizations.models import OrganizationMembership
        from apps.whatsapp.control import visible_sessions
        from tests.factories import make_membership
        org = make_org(name='Agency A')
        make_lead(self.user, org=org)                      # the person is also the agency's lead
        manager = make_user(role='developer')
        make_membership(manager, org, role=OrganizationMembership.Role.OWNER)
        _text('hi')
        platform = WhatsAppSession.objects.get(phone=PHONE, organization__isnull=True)
        self.assertIn(platform, visible_sessions(self.admin))
        self.assertNotIn(platform, visible_sessions(manager))


class SessionPerNumberTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)

    def test_each_number_has_its_own_session(self):
        org = _org_with_number()
        _text('hi', 'pn-a')
        WhatsAppSession.objects.filter(organization=org).update(
            conversation_mode=WhatsAppSession.ConversationMode.AGENT_MANAGED)
        _text('hi')                                         # the platform number
        sessions = WhatsAppSession.objects.filter(phone=PHONE)
        self.assertEqual(sessions.count(), 2)
        agency = sessions.get(organization=org)
        self.assertEqual(agency.conversation_mode, WhatsAppSession.ConversationMode.AGENT_MANAGED)
        self.assertEqual(sessions.get(organization__isnull=True).conversation_mode,
                         WhatsAppSession.ConversationMode.AI_MANAGED)

    def test_window_is_per_number(self):
        from apps.whatsapp.client import is_within_24h_window
        org = _org_with_number()
        _text('hi')                                         # only the platform number heard from them
        self.assertTrue(is_within_24h_window(PHONE, None))
        self.assertFalse(is_within_24h_window(PHONE, org.pk))


class OwnAgentsOnlyTest(TestCase):
    def setUp(self):
        self.user = make_client(phone='+' + PHONE)
        self.org = make_org(name='Agency A')
        other = make_org(name='Agency B')
        _, self.theirs = make_agent(org=other, primary_city='Lahore', cities=['Lahore'], is_verified=True, is_active=True,
                                    is_featured=True)
        make_agent(primary_city='Lahore', cities=['Lahore'], is_verified=True, is_active=True, is_featured=True)   # freelance

    def _connect(self):
        from apps.ai.tools import connect_to_agent
        set_context(self.user, PHONE, org=self.org)
        return connect_to_agent.__wrapped__(city='Lahore')

    def test_other_agencies_and_freelancers_are_never_picked(self):
        self.assertFalse(self._connect()['found'])
        lead = Lead.objects.get(user=self.user)
        self.assertEqual(lead.organization, self.org)

    def test_own_agent_is_picked(self):
        _, mine = make_agent(org=self.org, primary_city='Lahore', cities=['Lahore'], is_verified=True, is_active=True)
        result = self._connect()
        self.assertEqual(result['agent_id'], mine.pk)


class NoLeadTakeoverTest(TestCase):
    def test_unscoped_lead_is_not_taken_over(self):
        from apps.leads.utils import upsert_lead
        user = make_client()
        unscoped = make_lead(user)
        org = make_org(name='Agency A')
        upsert_lead(user, '', organization=org)
        unscoped.refresh_from_db()
        self.assertIsNone(unscoped.organization_id)
        self.assertTrue(Lead.objects.filter(user=user, organization=org).exists())


class ConciergeUnitsTest(TestCase):
    def test_wants_person(self):
        for m in ('talk to a human', 'Support', 'I need customer service', 'kisi se baat karni hai'):
            self.assertTrue(C.wants_person(m), m)
        for m in ('2 bed flat in Lahore', 'what is RealTron', 'supportive neighbourhood'):
            self.assertFalse(C.wants_person(m), m)

    def test_staff_facts_override(self):
        from apps.config.services import SystemConfigService
        with patch.object(SystemConfigService, 'get', return_value='- Custom fact.'):
            self.assertIn('- Custom fact.', C._system().text)
