"""
Organizations send WhatsApp only from their own number (owner decision 2026-12-09).

An organization without an active, complete OrgWhatsAppConfig is refused everywhere it
would send: it is never given the platform number (the WA_* settings / SystemConfig) in
its place. The platform number stays for platform traffic, called with ``org=None``:
login codes, user notifications and chats on the platform number. Meta is never called.
"""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.outbox import PermanentDeliveryError
from apps.leads.models import ConversationMessage as CM
from apps.whatsapp.client import OrgWhatsAppNotConfigured, get_wa_client, org_can_send
from apps.whatsapp.history import record
from apps.whatsapp.models import OrgWhatsAppConfig, WhatsAppSession
from tests.factories import make_agent, make_developer, make_lead, make_org, make_user
from tests.test_runtime import LOCMEM

PHONE = '+923001112233'
PLATFORM = {'wa_access_token': 'platform-tok', 'wa_phone_number_id': 'platform-pnid'}


def platform_config(key, default=''):
    return PLATFORM.get(key, default)


def connect(org, **kwargs):
    fields = dict(phone_number_id=f'pnid-{org.pk}', access_token='org-tok', is_active=True)
    fields.update(kwargs)
    return OrgWhatsAppConfig.objects.create(organization=org, **fields)


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@override_settings(CACHES=LOCMEM)
@patch('apps.config.services.SystemConfigService.get', side_effect=platform_config)
class ClientFactoryTest(TestCase):
    def test_platform_traffic_uses_the_platform_number(self, _cfg):
        client = get_wa_client(None)
        self.assertEqual((client._phone_number_id, client._access_token), ('platform-pnid', 'platform-tok'))
        self.assertTrue(org_can_send(None))

    def test_organization_uses_its_own_number(self, _cfg):
        org = make_org(name='Own')
        connect(org)
        client = get_wa_client(org)
        self.assertEqual((client._phone_number_id, client._access_token), (f'pnid-{org.pk}', 'org-tok'))
        self.assertTrue(org_can_send(org))

    def test_organization_without_a_number_is_refused(self, _cfg):
        org = make_org(name='None')
        self.assertFalse(org_can_send(org))
        with self.assertRaises(OrgWhatsAppNotConfigured):
            get_wa_client(org)

    def test_inactive_or_incomplete_config_is_refused(self, _cfg):
        for name, fields in (('Off', {'is_active': False}), ('NoTok', {'access_token': ''}),
                             ('NoNumber', {'phone_number_id': ''})):
            org = make_org(name=name)
            connect(org, **fields)
            with self.subTest(name), self.assertRaises(OrgWhatsAppNotConfigured):
                get_wa_client(org)
            self.assertFalse(org_can_send(org))

    def test_error_carries_a_stable_code(self, _cfg):
        org = make_org(name='Code')
        with self.assertRaises(OrgWhatsAppNotConfigured) as ctx:
            get_wa_client(org)
        self.assertEqual(ctx.exception.code, 'whatsapp.not_configured')


@override_settings(CACHES=LOCMEM)
class LeadDashboardSendTest(TestCase):
    """Send message / template / listing card from a lead: refused up front, nothing recorded or queued."""

    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        make_agent(org=self.org, is_active=True)
        self.person = make_user(phone=PHONE, name='Sara Khan')
        self.lead = make_lead(self.person, self.org)
        self.session = WhatsAppSession.objects.create(phone=PHONE.lstrip('+'), user=self.person,
                                                      organization=self.org)
        record(self.session, direction='inbound', body='hi', wa_message_id='wamid.in1')   # window open

    @patch('apps.whatsapp.client.requests.post')
    def test_send_message_is_409_without_own_number(self, post):
        r = api(self.owner).post(f'/api/v1/leads/{self.lead.pk}/send-message/', {'body': 'hello'}, format='json')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (409, 'whatsapp.not_configured'))
        post.assert_not_called()
        self.assertFalse(CM.objects.filter(direction='outbound').exists())

    @patch('apps.whatsapp.client.requests.post')
    def test_listing_card_is_409_without_own_number(self, post):
        from apps.core.models import OutboxMessage
        from tests.factories import make_property
        prop = make_property(org=self.org, status='published')
        r = api(self.owner).post(f'/api/v1/leads/{self.lead.pk}/send-listing/', {'property_id': str(prop.pk)},
                                 format='json', HTTP_IDEMPOTENCY_KEY='l1')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (409, 'whatsapp.not_configured'))
        self.assertFalse(OutboxMessage.objects.filter(kind='whatsapp.image').exists())
        post.assert_not_called()

    def test_send_message_goes_out_from_the_organizations_number(self):
        connect(self.org)
        resp = MagicMock(status_code=200)
        resp.json.return_value = {'messages': [{'id': 'wamid.OUT'}]}
        with patch('apps.whatsapp.client.requests.post', return_value=resp) as post:
            r = api(self.owner).post(f'/api/v1/leads/{self.lead.pk}/send-message/', {'body': 'hello'},
                                     format='json')
        self.assertEqual(r.status_code, 201, r.content)
        url = post.call_args.args[0]
        self.assertIn(f'/pnid-{self.org.pk}/messages', url)
        self.assertNotIn('platform', url)


@override_settings(CACHES=LOCMEM)
class OutboxDeliveryTest(TestCase):
    """A queued message whose organization has (since) no number fails for good; nothing is sent."""

    def setUp(self):
        cache.clear()
        self.org = make_org(name='Queued')
        self.person = make_user(phone=PHONE)
        self.lead = make_lead(self.person, self.org)
        self.session = WhatsAppSession.objects.create(phone=PHONE.lstrip('+'), user=self.person,
                                                      organization=self.org)

    def _row(self):
        row = record(self.session, direction='outbound', body='card', wa_message_id='')
        CM.objects.filter(pk=row.pk).update(delivery_status=CM.DeliveryStatus.QUEUED)
        return row

    @patch('apps.whatsapp.client.requests.post')
    def test_image_row_marked_failed(self, post):
        from apps.whatsapp.delivery import deliver_image
        row = self._row()
        with self.assertRaises(PermanentDeliveryError):
            deliver_image(SimpleNamespace(), {'message_id': str(row.pk), 'phone': PHONE, 'caption': 'x', 'link': ''})
        row.refresh_from_db()
        self.assertEqual((row.delivery_status, row.error_code), ('failed', 'whatsapp_not_configured'))
        post.assert_not_called()

    @patch('apps.whatsapp.client.requests.post')
    def test_template_row_marked_failed(self, post):
        from apps.whatsapp.delivery import deliver_template
        row = self._row()
        with self.assertRaises(PermanentDeliveryError):
            deliver_template(SimpleNamespace(), {'message_id': str(row.pk), 'phone': PHONE, 'name': 'hello_world'})
        row.refresh_from_db()
        self.assertEqual(row.error_code, 'whatsapp_not_configured')
        post.assert_not_called()

    @patch('apps.whatsapp.client.requests.post')
    def test_organization_text_is_permanent_failure(self, post):
        from apps.notifications.delivery import deliver_whatsapp_text
        msg = SimpleNamespace(organization_id=self.org.pk, attempts=1, max_attempts=5)
        with self.assertRaises(PermanentDeliveryError):
            deliver_whatsapp_text(msg, {'phone': PHONE, 'text': 'hi', 'skip_window_check': True})
        post.assert_not_called()

    @patch('apps.config.services.SystemConfigService.get', side_effect=platform_config)
    def test_platform_text_still_uses_the_platform_number(self, _cfg):
        from apps.notifications.delivery import deliver_whatsapp_text
        resp = MagicMock(status_code=200)
        resp.json.return_value = {'messages': [{'id': 'wamid.P'}]}
        msg = SimpleNamespace(organization_id=None, attempts=1, max_attempts=5)
        with patch('apps.whatsapp.client.requests.post', return_value=resp) as post:
            self.assertEqual(deliver_whatsapp_text(msg, {'phone': PHONE, 'text': 'hi', 'skip_window_check': True}),
                             'wamid.P')
        self.assertIn('/platform-pnid/messages', post.call_args.args[0])


@override_settings(CACHES=LOCMEM)
class CampaignTest(TestCase):
    def setUp(self):
        from apps.campaigns.models import Campaign
        self.dev, self.org = make_developer(org=make_org(name='Camp'))
        self.campaign = Campaign.objects.create(organization=self.org, created_by=self.dev, name='C',
                                                message_template='Hello')

    @patch('apps.campaigns.tasks.dispatch_campaign_to_recipients')
    def test_send_is_409_and_campaign_stays_draft(self, task):
        r = api(self.dev).post(f'/api/v1/campaigns/{self.campaign.id}/send/')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (409, 'whatsapp.not_configured'))
        task.delay.assert_not_called()
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, 'draft')

    @patch('apps.campaigns.campaign_manager.CampaignOrchestrator.dispatch_one')
    def test_dispatch_fails_campaign_when_number_was_removed(self, dispatch_one):
        from apps.campaigns.tasks import dispatch_campaign_to_recipients
        self.campaign.status = 'sending'
        self.campaign.save(update_fields=['status'])
        dispatch_campaign_to_recipients(str(self.campaign.id))
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, 'failed')
        dispatch_one.assert_not_called()

    @patch('apps.campaigns.campaign_manager.requests.get')
    def test_templates_never_come_from_the_platform_account(self, get):
        from apps.campaigns.campaign_manager import MetaTemplateFetcher
        with patch('apps.config.services.SystemConfigService.get',
                   side_effect={'wa_waba_id': 'platform-waba', **PLATFORM}.get):
            self.assertEqual(MetaTemplateFetcher().list_templates(self.org), [])
        get.assert_not_called()


@override_settings(CACHES=LOCMEM)
class ReEngagementTest(TestCase):
    @patch('apps.campaigns.re_engagement.ReEngagementPromptGenerator.generate')
    @patch('apps.campaigns.re_engagement.ReEngagementScanner.find_cold_leads')
    def test_leads_of_an_organization_without_a_number_are_skipped(self, find, generate):
        from apps.campaigns.re_engagement import run_reengagement_pass
        org = make_org(name='Cold')
        find.return_value = [make_lead(make_user(phone=PHONE), org)]
        with patch('apps.whatsapp.client.requests.post') as post:
            self.assertEqual(run_reengagement_pass(), 0)
        generate.assert_not_called()                # no AI spend for a message that cannot go out
        post.assert_not_called()


@override_settings(CACHES=LOCMEM)
class AuditFallbackLinkTest(TestCase):
    @patch('apps.whatsapp.client.requests.post')
    def test_fallback_link_is_skipped_quietly(self, post):
        from apps.audit.gateway import AuditMediaGateway
        AuditMediaGateway.send_fallback_link(PHONE, 'https://example.com/r.pdf', make_org(name='Audit'))
        post.assert_not_called()
