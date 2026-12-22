"""
QA-BE-051: an organization's slow AI server cannot take every background worker process.
QA-BE-053: the trial listing cap and the agent seat check of an approval hold when requests arrive together.
"""
import threading
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.db import close_old_connections, connection, transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from apps.ai import worker_room as W
from apps.ai.backends.errors import ProviderError
from apps.whatsapp import tasks as T
from tests.factories import make_agent, make_developer, make_property

TEXT = {'id': 'wamid.1', 'from': '923001234567', 'type': 'text', 'text': {'body': 'hi'}}


def elsewhere(call):
    """Run ``call`` as another worker process would (its own ``_held``)."""
    out = []
    t = threading.Thread(target=lambda: out.append(call()))
    t.start()
    t.join(10)
    return out[0]


def free():
    try:
        with W.slot():
            return True
    except ProviderError as exc:
        return exc.code


@override_settings(AI_OWN_WORKER_CALLS=1)
class WorkerRoomTest(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_one_process_stays_free(self):
        with W.slot():
            self.assertEqual(elsewhere(free), 'busy')
            self.assertTrue(free())                       # a call inside the turn shares its slot
            self.assertEqual(elsewhere(free), 'busy')     # and does not give it back early
        self.assertTrue(elsewhere(free))

    def test_a_failure_gives_the_slot_back(self):
        with self.assertRaises(RuntimeError), W.slot():
            raise RuntimeError
        self.assertTrue(elsewhere(free))

    def test_a_slot_that_expired_is_not_taken_from_its_new_holder(self):
        with W.slot():
            cache.set(W._key(0), 'somebody else')
        self.assertEqual(cache.get(W._key(0)), 'somebody else')

    def test_without_redis_the_message_is_answered(self):
        with patch.object(W.cache, 'add', side_effect=ConnectionError):
            self.assertTrue(free())

    def deliver(self, own=True, **kwargs):
        """One delivery of a text while another process holds the only slot: (was it processed, put back with)."""
        with patch.object(W, '_needs_slot', return_value=own), \
                patch.object(T, '_process_incoming', return_value='ok') as work, \
                patch.object(T.process_incoming_whatsapp_task, 'apply_async') as again:
            cache.set(W._key(0), 'another process')
            T.process_incoming_whatsapp_task.apply(args=[TEXT, 'pnid'], kwargs=kwargs)
        return work.called, again.call_args

    def test_a_message_waits_in_the_queue_not_in_the_worker(self):
        done, again = self.deliver(received_at=1.0)
        self.assertFalse(done)
        self.assertEqual(list(again.kwargs['args']), [TEXT, 'pnid'])
        self.assertEqual(again.kwargs['kwargs'], {'received_at': 1.0, 'waited': W.WAIT_STEP_S})
        self.assertEqual(again.kwargs['countdown'], W.WAIT_STEP_S)

    def test_it_does_not_wait_for_ever(self):
        self.assertEqual(self.deliver(waited=W.WAIT_MAX_S), (True, None))

    def test_organizations_on_the_platform_ai_never_wait(self):
        self.assertEqual(self.deliver(own=False), (True, None))

    def test_media_tasks_wait_too(self):
        cache.set(W._key(0), 'another process')
        for task, inner, args in (
                (T.transcribe_audio_task, '_transcribe_audio', ['m', 'audio/ogg', '92300', 'pnid', {}]),
                (T.process_image_task, '_process_image', ['m', 'image/png', '92300', 'pnid', '', {}]),
                (T.process_document_task, '_process_document', ['m', 'application/pdf', '92300', 'pnid', '', '', {}])):
            with self.subTest(inner), patch.object(W, '_needs_slot', return_value=True), \
                    patch.object(T, inner) as work, patch.object(task, 'apply_async') as again:
                task.apply(args=args)
                work.assert_not_called()
                self.assertEqual(again.call_args.kwargs['kwargs'], {'waited': W.WAIT_STEP_S})
                task.apply(args=args, kwargs={'waited': W.WAIT_MAX_S})
                self.assertEqual(list(work.call_args.args[1:]), args)


class LimitRaceTest(TransactionTestCase):
    def together(self, *calls):
        gate, results = threading.Barrier(len(calls)), []

        def run(call):
            close_old_connections()
            try:
                gate.wait(5)
                results.append(call())
            except Exception as exc:  # noqa: BLE001
                results.append(type(exc).__name__)
            finally:
                connection.close()
        threads = [threading.Thread(target=run, args=(c,)) for c in calls]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        return sorted(results, key=str)

    def test_the_tenth_trial_listing_is_created_once(self):
        import time

        from apps.properties.models import Property
        from apps.properties.views import _check_trial_limit
        _, org = make_developer()
        org.plan = 'trial'
        org.save(update_fields=['plan'])
        for _ in range(9):
            make_property(org=org)

        def create():
            with transaction.atomic():
                _check_trial_limit(org)
                time.sleep(0.2)
                make_property(org=org)
            return 'ok'
        self.assertEqual(self.together(*[create] * 4), ['PermissionDenied'] * 3 + ['ok'])
        self.assertEqual(Property.objects.filter(organization=org).count(), 10)

    def test_the_last_seat_goes_to_one_applicant(self):
        from apps.agents.models import Agent
        from apps.billing.ledger import count_agent_seats
        owner, org = make_developer()
        agents = []
        for _ in range(4):
            user, agent = make_agent(org=org)
            Agent.objects.filter(pk=agent.pk).update(registration_status='pending', is_active=False)
            type(user).objects.filter(pk=user.pk).update(is_active=False)
            org.memberships.filter(user=user).update(is_active=False)
            agents.append(agent)
        seats = count_agent_seats(org.pk) + 1

        def approve(agent):
            client = APIClient()
            client.force_authenticate(owner)
            return client.post(f'/api/v1/agents/{agent.pk}/approve/').status_code
        with patch('apps.billing.ledger.limits_for', return_value=SimpleNamespace(get=lambda k, d=None: seats)):
            results = self.together(*[lambda a=a: approve(a) for a in agents])
        self.assertEqual(results, [200, 402, 402, 402])
        self.assertEqual(count_agent_seats(org.pk), seats)
