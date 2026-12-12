"""KI-149: portal adapters must not hide request errors.

Before: every ``poll_listings`` logged and swallowed the error and returned ``[]``, so ``test/`` answered
``connected`` with 0 listings for a wrong key or address, and a sync with a bad key ended ``idle``. The
log line, and on a final failure ``error_detail``, carried the exception text, which for Zameen and
Rightmove holds the URL with the API key in its query string.

Now: adapters raise ``PortalError`` with a reason; ``test/`` answers ``error`` with a code; the sync task
marks the connection ``error`` at once for a refused key, after retries for an unreachable platform.
No message or log line carries the key. Partner APIs are faked here (``requests.get``); no real portal
is called.
"""
import logging
from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase
from rest_framework.test import APIClient

from apps.inventory.adapters.base import AdapterConfig, PortalError, fetch_json, listings_in
from apps.inventory.adapters.bayut import BayutAdapter
from apps.inventory.adapters.generic_rest import GenericRestAdapter
from apps.inventory.adapters.rightmove import RightmoveAdapter
from apps.inventory.adapters.zameen import ZameenAdapter
from apps.inventory.models import ExternalPlatformConnection
from tests.factories import make_developer

KEY = 'sk_live_SECRET123'
GET = 'apps.inventory.adapters.base.requests.get'
CONN = '/api/v1/inventory/connections/'


def response(status=200, body=None, json_error=False):
    r = MagicMock(status_code=status)
    if json_error:
        r.json.side_effect = ValueError('Expecting value')
    else:
        r.json.return_value = body if body is not None else {}
    return r


def leaky_connection_error(*args, **kwargs):
    # requests puts the full URL, query string included, in its exception text.
    raise requests.ConnectionError(f'HTTPSConnectionPool: Max retries exceeded with url: /v1/properties?api_key={KEY}')


def cfg(platform='zameen', base_url='https://partner.example.com'):
    return AdapterConfig(platform=platform, base_url=base_url, api_key=KEY, api_secret='s')


class FetchJsonTest(TestCase):
    def reason(self, **kw):
        with patch(GET, **kw):
            with self.assertRaises(PortalError) as ctx:
                fetch_json('https://partner.example.com/x', platform='zameen', params={'api_key': KEY})
        self.assertNotIn(KEY, str(ctx.exception))
        return ctx.exception.reason

    def test_http_statuses_map_to_reasons(self):
        for status, reason in ((401, 'auth'), (403, 'auth'), (404, 'not_found'), (410, 'not_found'),
                               (400, 'rejected'), (422, 'rejected'), (429, 'unreachable'),
                               (500, 'unreachable'), (503, 'unreachable')):
            with self.subTest(status=status):
                self.assertEqual(self.reason(return_value=response(status)), reason)

    def test_network_failures_are_unreachable(self):
        self.assertEqual(self.reason(side_effect=leaky_connection_error), 'unreachable')
        self.assertEqual(self.reason(side_effect=requests.Timeout('read timed out')), 'unreachable')

    def test_a_body_that_is_not_json_is_a_bad_response(self):
        self.assertEqual(self.reason(return_value=response(200, json_error=True)), 'bad_response')

    def test_only_unreachable_is_retryable(self):
        self.assertTrue(PortalError('unreachable').retryable)
        for reason in ('auth', 'not_found', 'rejected', 'bad_response'):
            self.assertFalse(PortalError(reason).retryable, reason)
        self.assertEqual(PortalError('auth').code, 'inventory.portal_auth')
        self.assertEqual(PortalError('nonsense').reason, 'bad_response')

    def test_the_log_line_does_not_carry_the_key(self):
        with self.assertLogs('apps.inventory.adapters.base', level='WARNING') as logs:
            self.reason(side_effect=leaky_connection_error)
            self.reason(return_value=response(401))
        self.assertNotIn(KEY, '\n'.join(logs.output))


class ListingsInTest(TestCase):
    def test_shapes(self):
        self.assertEqual(listings_in([{'a': 1}], 'results'), [{'a': 1}])
        self.assertEqual(listings_in({'results': [{'a': 1}]}, 'results'), [{'a': 1}])
        self.assertEqual(listings_in({'data': [1]}, 'results', 'data'), [1])
        self.assertEqual(listings_in({'results': None}, 'results'), [])
        # An account with nothing in it: the body has none of the keys.
        self.assertEqual(listings_in({'count': 0}, 'results'), [])

    def test_wrong_shapes_raise(self):
        for body in ('<html>', 42, {'results': 'oops'}, {'results': {'a': 1}}):
            with self.subTest(body=body), self.assertRaises(PortalError):
                listings_in(body, 'results')


class AdaptersRaiseTest(TestCase):
    ADAPTERS = ((ZameenAdapter, 'zameen', 'results'), (BayutAdapter, 'bayut', 'data'),
                (RightmoveAdapter, 'rightmove', 'properties'), (GenericRestAdapter, 'custom', 'results'))

    def test_a_refused_key_raises_instead_of_returning_nothing(self):
        for cls, platform, _ in self.ADAPTERS:
            with self.subTest(platform=platform), patch(GET, return_value=response(401)):
                with self.assertRaises(PortalError) as ctx:
                    cls(cfg(platform)).poll_listings(limit=1)
                self.assertEqual(ctx.exception.reason, 'auth')

    def test_listings_are_still_returned(self):
        for cls, platform, key in self.ADAPTERS:
            with self.subTest(platform=platform), patch(GET, return_value=response(200, {key: [{'id': 1}]})):
                self.assertEqual(cls(cfg(platform)).poll_listings(limit=1), [{'id': 1}])

    def test_default_base_url_is_used_when_none_is_stored(self):
        with patch(GET, return_value=response(200, {'results': []})) as get:
            ZameenAdapter(cfg('zameen', base_url='')).poll_listings(limit=1)
        self.assertTrue(get.call_args.args[0].startswith('https://api.zameen.com/v1/'))


class _ConnectionBase(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.conn = ExternalPlatformConnection.objects.create(
            org=self.org, platform='zameen', api_key=KEY, api_secret='s', base_url='https://partner.example.com')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.client.credentials(HTTP_X_ORGANIZATION_ID=str(self.org.pk))


class ConnectionTestActionTest(_ConnectionBase):
    def call(self, **kw):
        with patch(GET, **kw):
            r = self.client.post(f'{CONN}{self.conn.pk}/test/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn(KEY, r.content.decode())
        return r.json()

    def test_a_refused_key_is_an_error_with_a_code(self):
        body = self.call(return_value=response(401))
        self.assertEqual((body['status'], body['code']), ('error', 'inventory.portal_auth'))
        self.assertEqual(body['detail'], 'The platform refused the key.')

    def test_each_reason_reaches_the_client(self):
        for kw, code in (({'return_value': response(404)}, 'inventory.portal_not_found'),
                         ({'return_value': response(400)}, 'inventory.portal_rejected'),
                         ({'side_effect': leaky_connection_error}, 'inventory.portal_unreachable'),
                         ({'return_value': response(200, json_error=True)}, 'inventory.portal_bad_response')):
            with self.subTest(code=code):
                self.assertEqual(self.call(**kw)['code'], code)

    def test_an_empty_account_is_still_connected(self):
        body = self.call(return_value=response(200, {'results': []}))
        self.assertEqual((body['status'], body['listings']), ('connected', 0))
        self.assertNotIn('code', body)


class SyncTaskTest(_ConnectionBase):
    def run_task(self, retries=0, **kw):
        from apps.inventory.tasks import sync_external_platform
        with patch(GET, **kw):
            result = sync_external_platform.apply(args=[str(self.conn.pk)], retries=retries)
        self.conn.refresh_from_db()
        return result

    def test_a_refused_key_fails_the_sync_at_once(self):
        result = self.run_task(return_value=response(401))
        self.assertEqual(result.state, 'SUCCESS')  # no retry: the same key fails the same way
        self.assertEqual(self.conn.sync_status, 'error')
        self.assertEqual(self.conn.error_detail, 'The platform refused the key.')
        self.assertIsNone(self.conn.last_synced_at)

    def test_an_unreachable_platform_is_retried(self):
        from celery.exceptions import Retry
        with self.assertRaises(Retry):  # test settings propagate task exceptions
            self.run_task(side_effect=leaky_connection_error)
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.sync_status, 'syncing')

    def test_an_unreachable_platform_fails_after_the_last_retry_without_the_key(self):
        self.run_task(retries=5, side_effect=leaky_connection_error)
        self.assertEqual(self.conn.sync_status, 'error')
        self.assertEqual(self.conn.error_detail, 'The platform could not be reached.')

    def test_an_unexpected_error_does_not_echo_its_text(self):
        with patch('apps.inventory.sync_engine.InventorySyncOrchestrator.run_sync',
                   side_effect=RuntimeError(f'boom {KEY}')):
            self.run_task(retries=5, return_value=response(200))
        self.assertEqual(self.conn.sync_status, 'error')
        self.assertNotIn(KEY, self.conn.error_detail)

    def test_a_good_sync_clears_an_old_error(self):
        self.conn.sync_status, self.conn.error_detail = 'error', 'The platform refused the key.'
        self.conn.save()
        self.run_task(return_value=response(200, {'results': []}))
        self.assertEqual((self.conn.sync_status, self.conn.error_detail), ('idle', ''))
        self.assertIsNotNone(self.conn.last_synced_at)

    def test_no_log_line_carries_the_key(self):
        with self.assertLogs('apps.inventory', level='DEBUG') as logs:
            logging.getLogger('apps.inventory').debug('start')
            self.run_task(retries=5, side_effect=leaky_connection_error)
            self.run_task(return_value=response(401))
        self.assertNotIn(KEY, '\n'.join(logs.output))
