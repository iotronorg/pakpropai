"""QA-BE-066 / 067: buffered replies of a disconnected organization; the same dashboard message sent twice."""
import time
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from apps.core.errors import ApiError
from apps.leads import messaging
from apps.leads.models import ConversationMessage, Lead
from apps.resilience.fallbacks import MetaLocalBuffer
from apps.whatsapp.client import WhatsAppSendFailed
from apps.whatsapp.models import OrgWhatsAppConfig, WhatsAppSession
from apps.whatsapp.resend import resend_buffered
from tests.factories import make_client, make_developer

SEND = 'apps.whatsapp.client.WhatsAppClient.send_text'


def _connected(name):
    owner, org = make_developer(org_name=name)
    OrgWhatsAppConfig.objects.update_or_create(organization=org, defaults={
        'access_token': 't', 'phone_number_id': f'pn-{name}', 'is_active': True})
    return owner, type(org).objects.get(pk=org.pk)


class ResendTest(TestCase):
    def setUp(self):
        _, self.gone = _connected('gone')
        _, self.fine = _connected('fine')
        OrgWhatsAppConfig.objects.filter(organization=self.gone).update(is_active=False)
        self.buffer = {str(self.gone.pk): [self._entry('111')], str(self.fine.pk): [self._entry('222')]}

    def _entry(self, phone):
        return {'phone': phone, 'text': 'reply', 'kind': 'text', 'at': time.time()}

    def _run(self, order, send=None):
        with patch.object(MetaLocalBuffer, 'buffered_org_ids', return_value=order), \
                patch.object(MetaLocalBuffer, 'flush_buffer', side_effect=lambda o: self.buffer.pop(o, [])), \
                patch('apps.whatsapp.client.is_within_24h_window', return_value=True), \
                patch(SEND, side_effect=send, autospec=True, return_value={}) as sent:
            return resend_buffered(), sent

    def test_disconnected_organization_does_not_stop_the_others(self):
        counts, sent = self._run([str(self.gone.pk), str(self.fine.pk)])
        self.assertEqual([c.args[1] for c in sent.call_args_list], ['222'])
        self.assertEqual(counts['resent'], 1)
        self.assertIn(str(self.gone.pk), self.buffer)       # kept: it expires by itself, or goes out on reconnect

    def test_deleted_organization_never_uses_the_platform_number(self):
        gone = '00000000-0000-4000-8000-000000000001'
        self.buffer[gone] = [self._entry('333')]
        _, sent = self._run([gone, str(self.fine.pk)])
        self.assertEqual([c.args[1] for c in sent.call_args_list], ['222'])

    def test_unexpected_error_does_not_lose_the_rest(self):
        self.buffer[str(self.fine.pk)] = [self._entry('222'), self._entry('444')]
        calls = []

        def send(_, phone, *a, **k):
            calls.append(phone)
            if phone == '222':
                raise RuntimeError('unexpected')
            return {}
        at = self.buffer[str(self.fine.pk)][0]['at']
        with patch.object(MetaLocalBuffer, 'buffer_message') as kept:
            self._run([str(self.fine.pk)], send)
        self.assertEqual(calls, ['222', '444'])
        kept.assert_called_once_with(str(self.fine.pk), '222', 'reply', at=at)      # tried again until it expires


class SameMessageTwiceTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = _connected('agency')
        person = make_client()
        self.lead = Lead.objects.create(user=person, organization=self.org)
        WhatsAppSession.objects.create(phone=person.phone.lstrip('+'), user=person, organization=self.org,
                                       last_inbound_at=timezone.now())

    def test_parallel_request_with_the_same_key_sends_once(self):
        """The second request arrives while the first is still talking to WhatsApp."""
        sent, second = [], []

        def send(*a, **k):
            sent.append(1)
            if len(sent) == 1:
                try:
                    messaging.send_text(self.lead, self.owner, 'Hello', key='k1')
                except ApiError as exc:
                    second.append(exc)
            return {'messages': [{'id': f'wamid.{len(sent)}'}]}
        with patch(SEND, side_effect=send):
            msg, created = messaging.send_text(self.lead, self.owner, 'Hello', key='k1')
        self.assertEqual(len(sent), 1)
        self.assertEqual(second[0].status_code, 409)
        self.assertTrue(created)
        self.assertEqual(messaging.send_text(self.lead, self.owner, 'Hello', key='k1'), (msg, False))
        self.assertEqual(ConversationMessage.objects.filter(lead=self.lead).count(), 1)

    def test_key_can_be_used_again_after_a_failure(self):
        with patch(SEND, side_effect=WhatsAppSendFailed('no')), self.assertRaises(ApiError):
            messaging.send_text(self.lead, self.owner, 'Hello', key='k2')
        with patch(SEND, return_value={'messages': [{'id': 'wamid.9'}]}) as again:
            self.assertTrue(messaging.send_text(self.lead, self.owner, 'Hello', key='k2')[1])
        again.assert_called_once()
