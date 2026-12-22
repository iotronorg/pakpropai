"""QA-BE-062…064: voice notes, photos and documents clients send to an organization's own WhatsApp number."""
from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase

from apps.leads.models import ConversationMessage
from apps.whatsapp import tasks
from apps.whatsapp.media_services import MediaError, WhatsAppMediaDownloader
from apps.whatsapp.models import OrgWhatsAppConfig
from tests.factories import make_developer

GET = 'apps.whatsapp.media_services.requests.get'
VOICE = 'audio/ogg; codecs=opus'                      # what WhatsApp sends for every voice note


def _answer(status=200, body=None, data=b'OggS-voice'):
    r = MagicMock(status_code=status, text=f'HTTP {status}')
    r.json.return_value = body if body is not None else {'url': 'https://lookaside.example/m'}
    r.iter_content.side_effect = lambda chunk_size=0: iter([data])
    r.raise_for_status.side_effect = requests.HTTPError(f'HTTP {status}') if status >= 400 else None
    return r


class MediaTest(TestCase):
    def setUp(self):
        _, self.org = make_developer(org_name='Agency')
        self.org.wa_phone_number_id = 'pn-agency'
        self.org.save(update_fields=['wa_phone_number_id'])
        OrgWhatsAppConfig.objects.update_or_create(organization=self.org, defaults={
            'access_token': 'agency-token', 'phone_number_id': 'pn-agency', 'is_active': True})
        platform = patch.object(WhatsAppMediaDownloader, '_token', return_value='platform-token')
        platform.start()
        self.addCleanup(platform.stop)

    def _message(self, kind='audio', mime=VOICE):
        return {'id': 'wamid.1', 'from': '923009990001', 'type': kind, kind: {'id': 'media1', 'mime_type': mime}}

    def _voice(self, get):
        message = self._message()
        with patch(GET, side_effect=get) as http, \
                patch('apps.whatsapp.stt_services.STTService.transcribe',
                      return_value=MagicMock(text='5 marla DHA', provider='x', language='en')) as stt, \
                patch.object(tasks, '_safe_route') as route:
            tasks.transcribe_audio_task('media1', VOICE, '923009990001', 'pn-agency', message)
        return message, http, stt, route

    def test_voice_note_with_codec_is_transcribed(self):
        message, _, stt, _ = self._voice([_answer(), _answer()])
        self.assertEqual(message['audio']['_transcript'], '5 marla DHA')
        stt.assert_called_once()
        self.assertEqual(stt.call_args.args[1], 'audio/ogg')

    def test_download_uses_the_organizations_token(self):
        _, http, _, _ = self._voice([_answer(), _answer()])
        self.assertEqual({c.kwargs['headers']['Authorization'] for c in http.call_args_list}, {'Bearer agency-token'})

    def test_platform_number_uses_the_platform_token(self):
        with patch(GET, side_effect=[_answer(), _answer()]) as http:
            WhatsAppMediaDownloader.download('media1', 'audio/ogg')
        self.assertEqual({c.kwargs['headers']['Authorization'] for c in http.call_args_list}, {'Bearer platform-token'})

    def test_photo_and_document_use_the_organizations_token(self):
        for kind, task, extra in (('image', tasks.process_image_task, ('',)),
                                  ('document', tasks.process_document_task, ('deed.pdf', ''))):
            with self.subTest(kind=kind), patch(GET, side_effect=[_answer(), _answer()]) as http, \
                    patch.object(WhatsAppMediaDownloader, '_clean', side_effect=lambda d, m: (d, m)), \
                    patch.object(tasks, '_safe_route'):
                mime = 'image/jpeg' if kind == 'image' else 'application/pdf'
                task('media1', mime, '923009990001', 'pn-agency', *extra, self._message(kind, mime))
                self.assertEqual({c.kwargs['headers']['Authorization'] for c in http.call_args_list},
                                 {'Bearer agency-token'})

    def test_meta_server_error_is_a_media_error(self):
        broken = _answer()
        broken.iter_content.side_effect = requests.exceptions.ChunkedEncodingError('cut off')
        for name, answers in (('resolve 500', [_answer(500)]), ('download 500', [_answer(), _answer(503)]),
                              ('download 403', [_answer(), _answer(403)]), ('cut off', [_answer(), broken])):
            with self.subTest(name), patch(GET, side_effect=answers), self.assertRaises(MediaError):
                WhatsAppMediaDownloader.download('media1', 'audio/ogg')

    def test_message_reaches_the_team_when_the_download_fails(self):
        for kind, task, extra in (('audio', tasks.transcribe_audio_task, ()),
                                  ('image', tasks.process_image_task, ('',)),
                                  ('document', tasks.process_document_task, ('deed.pdf', ''))):
            for status in (500, 429):
                with self.subTest(kind=kind, status=status), patch(GET, return_value=_answer(status)), \
                        patch.object(tasks, '_safe_route') as route:
                    task.push_request(retries=task.max_retries)
                    try:
                        task.run('media1', 'x/y', '923009990001', 'pn-agency', *extra, self._message(kind))
                    finally:
                        task.pop_request()
                    route.assert_called_once()

    def test_media_task_survives_a_killed_worker(self):
        for task in (tasks.transcribe_audio_task, tasks.process_image_task, tasks.process_document_task):
            with self.subTest(task.name):
                self.assertTrue(task.acks_late)
                self.assertTrue(task.reject_on_worker_lost)

    def test_redelivered_media_message_is_answered_once(self):
        from apps.whatsapp.inbound_resilience import mark_side_effect
        sent = []

        def answer(*_):
            mark_side_effect()
            sent.append(1)
        with patch(GET, side_effect=lambda *a, **k: _answer()), patch('apps.whatsapp.router.MessageRouter.route', answer), \
                patch('apps.whatsapp.stt_services.STTService.transcribe',
                      return_value=MagicMock(text='hi', provider='x', language='en')):
            for _ in range(2):
                tasks.transcribe_audio_task('media1', VOICE, '923009990001', 'pn-agency', self._message())
        self.assertEqual(len(sent), 1)

    def test_message_stays_when_the_media_worker_cannot_be_queued(self):
        with patch.object(tasks.transcribe_audio_task, 'delay', side_effect=ConnectionError('broker')), \
                patch('apps.whatsapp.client.WhatsAppClient.mark_read'), \
                patch('apps.whatsapp.inbound_resilience.dead_letter') as parked:
            tasks.process_incoming_whatsapp_task(self._message(), 'pn-agency')
        parked.assert_called_once()


class RefusedTextTest(TestCase):
    def test_refused_message_is_kept_for_the_team(self):
        """Ordinary text can look like an instruction ("Security system: yes"): the team must still see it."""
        from apps.whatsapp.router import MessageRouter
        _, org = make_developer(org_name='Agency')
        org.wa_phone_number_id = 'pn-agency'
        org.save(update_fields=['wa_phone_number_id'])
        text = 'Security system: yes. Parking for two cars?'
        with patch.object(MessageRouter, '_send_and_log'):
            MessageRouter.route({'id': 'wamid.2', 'type': 'text', 'text': {'body': text}}, '923009990002', 'pn-agency')
        self.assertTrue(ConversationMessage.objects.filter(body=text, session__organization=org).exists())
