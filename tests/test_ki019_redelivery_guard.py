"""
KI-019 residual: ``acks_late`` re-delivers an inbound WhatsApp message whose
worker died. If that worker had already answered, the re-delivery must not
answer again (ADR-012: a duplicate reply is worse than one lost turn).

"Re-delivery" is simulated by running the task twice with the same message,
which is exactly what the broker does after a worker is lost.
"""
from unittest.mock import MagicMock, patch

from django.test import TestCase
from prometheus_client import REGISTRY

from apps.whatsapp import inbound_resilience as ir
from apps.whatsapp.tasks import process_incoming_whatsapp_task

ROUTE = 'apps.whatsapp.router.MessageRouter.route'


def _msg(n, **extra):
    return {'id': f'wamid.ki019.{n}', 'from': '923001234567', 'type': 'text',
            'text': {'body': 'Hi'}, **extra}


def _deliver(message):
    return process_incoming_whatsapp_task.apply(args=[message, 'pnid-ki019'])


def _processed(result):
    return REGISTRY.get_sample_value(
        'realtron_webhook_processed_total', {'gateway': 'whatsapp', 'result': result}) or 0.0


@patch('apps.whatsapp.client.WhatsAppClient.mark_read')
class RedeliveryGuardTest(TestCase):

    def test_redelivery_after_a_reply_is_skipped(self, _mr):
        msg = _msg(1)
        before = _processed('duplicate')
        with patch(ROUTE, side_effect=lambda *a, **kw: ir.mark_side_effect()) as route:
            _deliver(msg)
            _deliver(msg)
        route.assert_called_once()
        self.assertEqual(_processed('duplicate') - before, 1)

    def test_real_client_send_marks_the_message(self, _mr):
        """The marker comes from the client itself, not from the router."""
        from apps.whatsapp.client import get_wa_client
        msg = _msg(2)

        def reply(message, phone, pnid):
            get_wa_client(None).send_text(phone, 'Hello!', skip_window_check=True)

        with patch('apps.whatsapp.client._post_checked', return_value={}) as post, \
             patch(ROUTE, side_effect=reply):
            _deliver(msg)
            _deliver(msg)
        self.assertEqual(post.call_count, 1)

    def test_crash_after_reply_then_redelivery_sends_nothing_more(self, _mr):
        msg = _msg(3)

        def reply_then_crash(*a, **kw):
            ir.mark_side_effect()
            raise RuntimeError('worker blew up after replying')

        with patch(ROUTE, side_effect=reply_then_crash):
            _deliver(msg)
        with patch(ROUTE) as route:
            _deliver(msg)
        route.assert_not_called()

    def test_redelivery_without_a_reply_is_processed_again(self, _mr):
        msg = _msg(4)
        with patch(ROUTE, side_effect=RuntimeError('crashed before answering')):
            _deliver(msg)
        with patch(ROUTE) as route:
            _deliver(msg)
        route.assert_called_once()

    def test_other_messages_are_not_affected(self, _mr):
        with patch(ROUTE, side_effect=lambda *a, **kw: ir.mark_side_effect()) as route:
            _deliver(_msg(5))
            _deliver(_msg(6))
        self.assertEqual(route.call_count, 2)

    def test_media_dispatch_counts_as_answered(self, _mr):
        msg = _msg(7, type='image', image={'id': 'media-1', 'mime_type': 'image/jpeg'})
        with patch('apps.whatsapp.tasks.process_image_task.delay') as delay:
            _deliver(msg)
            _deliver(msg)
        delay.assert_called_once()

    def test_cache_down_fails_open(self, _mr):
        """Without the cache the guard is absent; messages are still processed."""
        msg = _msg(8)
        broken = MagicMock(get=MagicMock(side_effect=ConnectionError), set=MagicMock(side_effect=ConnectionError))
        with patch('django.core.cache.cache', broken), \
             patch(ROUTE, side_effect=lambda *a, **kw: ir.mark_side_effect()) as route:
            _deliver(msg)
            _deliver(msg)
        self.assertEqual(route.call_count, 2)

    def test_marker_expires_with_the_webhook_key(self, _mr):
        self.assertEqual(ir.ANSWERED_TTL, 48 * 3600)
        with patch('django.core.cache.cache') as cache:
            ir.remember_answered('wamid.x')
        cache.set.assert_called_once_with('wa:inbound:answered:wamid.x', 1, 48 * 3600)


class MarkerUnitTest(TestCase):

    def test_only_the_first_side_effect_writes(self):
        with patch.object(ir, 'remember_answered') as remember:
            with ir.track_side_effects('wamid.u1'):
                ir.mark_side_effect()
                ir.mark_side_effect()
        remember.assert_called_once_with('wamid.u1')

    def test_untracked_or_anonymous_effects_write_nothing(self):
        with patch.object(ir, 'remember_answered') as remember:
            ir.mark_side_effect()
            with ir.track_side_effects():
                ir.mark_side_effect()
        remember.assert_not_called()

    def test_empty_id_is_never_answered(self):
        ir.remember_answered('')
        self.assertFalse(ir.already_answered(''))
