"""
QA-BE-045: a server a customer chose cannot hold our threads (wall-clock limit, shared operation limit, slots).
QA-BE-046 / QA-BE-047: a double-clicked invoice request, and two people taking the last agent seat.
"""
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.db import close_old_connections, connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from apps.ai import llm, providers as P
from apps.ai.backends import errors as E, wire
from apps.ai.models import AIProviderConfig
from apps.billing.manual import request_invoice
from apps.billing.models import InvoiceRequest
from apps.core import outbound
from apps.organizations.membership import invite_member
from tests.factories import make_developer, make_user


class DripServer:
    """Answers one connection a byte at a time, for 6 seconds unless the client goes away."""

    def __init__(self, first: bytes):
        self._listen = socket.socket()
        self._listen.bind(('127.0.0.1', 0))
        self._listen.listen()
        self.url = f'http://127.0.0.1:{self._listen.getsockname()[1]}/'
        threading.Thread(target=self._run, args=(first,), daemon=True).start()

    def _run(self, first):
        conn, _ = self._listen.accept()
        try:
            conn.recv(65536)
            conn.sendall(first)
            for _ in range(30):
                conn.sendall(b'a')
                time.sleep(.2)
        except OSError:
            pass
        finally:
            conn.close()
            self._listen.close()


HEADERS, BODY = b'HTTP/1.1 200 OK\r\nX-Slow: ', b'HTTP/1.1 200 OK\r\nContent-Length: 999\r\n\r\n'


class WallClockTest(SimpleTestCase):
    def held(self, call):
        started = time.monotonic()
        with self.assertRaises(requests.Timeout):
            call()
        return time.monotonic() - started

    def test_slow_headers_and_slow_bodies_end_at_the_timeout(self):
        for first in (HEADERS, BODY):
            with self.subTest(first):
                url = DripServer(first).url
                self.assertLess(self.held(lambda: outbound.bounded(
                    'GET', url, timeout=1, max_bytes=1000, guarded=False)), 2.5)

    def test_portal_calls_have_the_same_limit(self):
        with patch.object(outbound, 'is_public_ip', return_value=True):
            url = DripServer(HEADERS).url
            self.assertLess(self.held(lambda: outbound.get(url, deadline=1)), 2.5)

    def test_portal_answers_are_limited_in_size(self):
        with patch.object(outbound, 'is_public_ip', return_value=True), patch.object(outbound, 'MAX_BYTES', 3), \
                self.assertRaises(outbound.ResponseTooLarge):
            outbound.get(DripServer(b'HTTP/1.1 200 OK\r\nContent-Length: 200000\r\n\r\n' + b'x' * 100000).url)

    def test_an_operation_shares_one_limit(self):
        given = []

        def slow(method, url, *, timeout, **kw):
            given.append(timeout)
            time.sleep(.3)
            return 503, b'{}', {'Retry-After': '0'}
        with patch('apps.core.outbound.bounded', slow), wire.time_limit(1.2), self.assertRaises(E.ProviderError) as ctx:
            wire.request('GET', 'https://x.example/', headers={}, timeout=30)
        self.assertEqual((ctx.exception.code, len(given)), ('timeout', 1))     # the retry has under a second left
        self.assertLess(given[0], 1.3)


@override_settings(AI_OWN_WEB_CALLS=2, AI_OWN_WEB_CALLS_PER_ORG=1)
class RoomTest(SimpleTestCase):
    def config(self, org):
        return AIProviderConfig(provider='local', organization_id=org, base_url='https://x.example', model='m')

    def busy(self, org):
        """What another thread gets while this one holds its slots."""
        out = []

        def ask():
            try:
                with P.room(self.config(org)):
                    out.append(False)
            except E.ProviderError as exc:
                out.append(exc.code)
        t = threading.Thread(target=ask)
        t.start()
        t.join()
        return out[0]

    def test_one_organization_and_all_together(self):
        a, b, c = (f'00000000-0000-0000-0000-00000000000{n}' for n in 'abc')
        with P.room(self.config(a)):
            self.assertEqual((self.busy(a), self.busy(b)), ('busy', False))
            inside, leave = threading.Event(), threading.Event()

            def hold():
                with P.room(self.config(b)):
                    inside.set()
                    leave.wait(5)
            t = threading.Thread(target=hold)
            t.start()
            inside.wait(5)
            self.assertEqual(self.busy(c), 'busy')                  # both slots of the process are taken
            leave.set()
            t.join()
            with P.room(self.config(a)):                            # a call inside a call shares its slot
                pass
        self.assertEqual((self.busy(a), dict(P._slots)), (False, {}))

    def test_a_failure_gives_the_slot_back(self):
        with self.assertRaises(RuntimeError), P.room(self.config('x')):
            raise RuntimeError
        self.assertFalse(self.busy('x'))

    def test_workers_have_their_own_slots(self):
        cache.clear()
        with patch('celery.current_task', SimpleNamespace(name='t')), P.room(self.config('a')):
            self.assertEqual(dict(P._slots), {})
            self.assertIsNotNone(wire._until.get())


class BusyTest(TestCase):
    def test_busy_is_not_the_providers_fault(self):
        cache.clear()
        user, org = make_developer()
        config = AIProviderConfig.objects.create(organization=org, provider='openai', api_key='sk-' + 'a' * 20,
                                                 model='m', is_active=True, status='connected')
        with override_settings(AI_OWN_WEB_CALLS=0), patch('apps.core.outbound.bounded') as net:
            for _ in range(6):
                with self.assertRaisesMessage(llm.LLMUnavailable, 'openai: busy'):
                    llm.complete_text('x', organization=org)
            self.assertEqual(P.check(config).code, 'busy')
        net.assert_not_called()
        config.refresh_from_db()
        self.assertEqual((config.status, P.blocked(config)), ('connected', False))


class RaceTest(TransactionTestCase):
    def together(self, *calls):
        gate, results = threading.Barrier(len(calls)), []

        def run(call):
            close_old_connections()
            try:
                gate.wait(5)
                results.append(call() and 'ok')
            except Exception as exc:  # noqa: BLE001
                results.append(getattr(exc, 'error_code', None) or type(exc).__name__)
            finally:
                connection.close()
        threads = [threading.Thread(target=run, args=(c,)) for c in calls]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        return sorted(results)

    def test_a_double_clicked_invoice_request(self):
        owner, org = make_developer()
        for _ in range(5):
            InvoiceRequest.objects.all().delete()
            self.assertEqual(self.together(*[lambda: request_invoice(org, 'basic', by=owner)] * 4), ['ok'] * 4)
            self.assertEqual(InvoiceRequest.objects.count(), 1)

    def test_the_last_agent_seat_is_taken_once(self):
        owner, org = make_developer()
        from apps.billing.ledger import count_agent_seats
        seats = count_agent_seats(org.pk) + 1
        people = [make_user() for _ in range(4)]
        with patch('apps.billing.ledger.limits_for', return_value={'max_agents': seats}), \
                patch('apps.billing.limits.limits_for', return_value={'max_agents': seats}):
            results = self.together(*[lambda u=u: invite_member(owner, org, u, 'agent') for u in people])
        self.assertEqual(results.count('ok'), 1, results)
        self.assertEqual(count_agent_seats(org.pk), seats)
        self.assertNotIn('IntegrityError', results)
