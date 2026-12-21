"""
KI-114 / T-5102 (owner 2026-11-30): failed WhatsApp replies are resent for up to an hour,
inside the 24-hour window, while the circuit is closed; older ones and documents are dropped.
"""
from unittest import mock

from django.test import TestCase, override_settings

from apps.whatsapp import resend as R
from apps.whatsapp.client import WhatsAppSendFailed

NOW = 1_800_000_000.0


class FakeClient:
    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    def send_text(self, phone, text, buffer_on_failure=True):
        assert buffer_on_failure is False             # never re-buffered silently by the client
        if phone in self.fail:
            raise WhatsAppSendFailed('down')
        self.sent.append((phone, text))
        return {'messages': [{'id': 'x'}]}


@override_settings(WA_RESEND_MAX_AGE_SECONDS=3600)
class ResendTest(TestCase):
    def run_with(self, entries, client, window=lambda phone, org_id=None: phone != '+closed', circuit_open=False):
        buffered = []
        with mock.patch('apps.resilience.fallbacks.MetaLocalBuffer.buffered_org_ids', return_value=['None']), \
             mock.patch('apps.resilience.fallbacks.MetaLocalBuffer.flush_buffer', return_value=entries), \
             mock.patch('apps.resilience.fallbacks.MetaLocalBuffer.buffer_message',
                        side_effect=lambda *a, **k: buffered.append((a, k))), \
             mock.patch('apps.whatsapp.client.get_wa_client', return_value=client), \
             mock.patch('apps.whatsapp.client.is_within_24h_window', side_effect=window), \
             mock.patch('apps.resilience.resilience_engine.meta_cloud_api_circuit.is_open',
                        return_value=circuit_open):
            return R.resend_buffered(now=NOW), buffered

    def test_outcomes(self):
        client = FakeClient(fail={'+down'})
        entries = [
            {'phone': '+fresh', 'text': 'hello', 'kind': 'text', 'at': NOW - 600},
            {'phone': '+old', 'text': 'late', 'kind': 'text', 'at': NOW - 3601},
            {'phone': '+legacy', 'text': 'no time'},                        # buffered before this change
            {'phone': '+closed', 'text': 'x', 'kind': 'text', 'at': NOW - 60},
            {'phone': '+doc', 'text': '[DOC] a.pdf', 'kind': 'document', 'at': NOW - 60},
            {'phone': '+down', 'text': 'retry me', 'kind': 'text', 'at': NOW - 120},
        ]
        counts, buffered = self.run_with(entries, client)
        self.assertEqual(client.sent, [('+fresh', 'hello')])
        self.assertEqual(counts, {'resent': 1, 'expired': 2, 'window_closed': 1, 'document': 1, 'failed_again': 1})
        (args, kwargs), = buffered                                          # kept with its original age
        self.assertEqual(args[1:3], ('+down', 'retry me'))
        self.assertEqual(kwargs['at'], NOW - 120)

    def test_nothing_is_sent_while_the_circuit_is_open(self):
        client = FakeClient()
        counts, _ = self.run_with([{'phone': '+a', 'text': 't', 'at': NOW}], client, circuit_open=True)
        self.assertEqual(client.sent, [])
        self.assertEqual(sum(counts.values()), 0)

    def test_task_is_scheduled(self):
        from django.conf import settings
        entry = settings.CELERY_BEAT_SCHEDULE['resend-buffered-replies']
        self.assertEqual(entry['task'], 'apps.whatsapp.tasks.resend_buffered_replies')
        self.assertLessEqual(entry['schedule'], 300)

    def test_buffer_entries_carry_time_and_kind(self):
        from apps.resilience import fallbacks as F
        pipe = mock.MagicMock()
        with mock.patch.object(F, '_r', return_value=mock.MagicMock(pipeline=lambda: pipe)):
            F.MetaLocalBuffer.buffer_message('org', '+1', 'hi', kind='document', at=123.0)
        import json
        entry = json.loads(pipe.rpush.call_args[0][1])
        self.assertEqual((entry['kind'], entry['at']), ('document', 123.0))
