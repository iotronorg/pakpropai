"""The login code's WhatsApp payload matches Meta's copy-code authentication template."""
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.whatsapp.client import WhatsAppClient

SENT = {'messages': [{'id': 'wamid.1'}]}


class OTPTemplatePayloadTest(SimpleTestCase):

    def _send(self, template_name):
        with patch('apps.config.services.SystemConfigService.get', return_value=template_name), \
             patch('apps.whatsapp.client._post_checked', return_value=SENT) as post:
            resp = WhatsAppClient('token', '123').send_otp('+923001234567', '482913', buffer_on_failure=False)
        self.assertEqual(resp, SENT)
        post.assert_called_once()
        return post.call_args.args[2]

    def test_template_carries_the_code_in_body_and_button(self):
        payload = self._send('realtron_login_code')
        self.assertEqual(payload['type'], 'template')
        self.assertEqual(payload['to'], '923001234567')
        code = [{'type': 'text', 'text': '482913'}]
        self.assertEqual(payload['template'], {
            'name': 'realtron_login_code',
            'language': {'code': 'en_US'},
            'components': [
                {'type': 'body', 'parameters': code},
                {'type': 'button', 'sub_type': 'url', 'index': '0', 'parameters': code},
            ],
        })
