"""KI-161: an organization's portal address cannot make our servers call an internal service."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.core import outbound
from apps.inventory.adapters.base import PortalError, fetch_json
from apps.inventory.models import ExternalPlatformConnection, WebhookDeliveryRecord
from apps.inventory.tasks import dispatch_delta_to_platform, sync_external_platform
from tests.factories import make_developer


class _Server:
    """A local HTTP server that records what reaches it; ``location`` makes it redirect."""

    def __init__(self, location=None):
        hits = self.hits = []

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                hits.append(self.path)
                self.send_response(302 if location else 200)
                if location:
                    self.send_header('Location', location)
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'[]')
            do_GET = do_POST = _answer

            def log_message(self, *args):
                pass
        self.httpd = HTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


class AddressRulesTest(SimpleTestCase):
    def test_ips(self):
        for ip in ('127.0.0.1', '10.0.0.5', '172.18.0.2', '192.168.1.1', '169.254.169.254', '100.64.0.1', '0.0.0.0',
                   '::1', 'fe80::1%eth0', 'fd00:ec2::254', '::ffff:127.0.0.1', '64:ff9b::a9fe:a9fe'):
            self.assertFalse(outbound.is_public_ip(ip), ip)
        for ip in ('8.8.8.8', '2606:4700:4700::1111', '64:ff9b::808:808'):
            self.assertTrue(outbound.is_public_ip(ip), ip)

    def test_urls(self):
        for url in ('http://localhost:6379', 'http://redis:6379', 'http://169.254.169.254/latest', 'https://[::1]/',
                    'https://10.0.0.5/feed', 'ftp://feed.example.com', 'https://db.internal', 'https://x.localhost.'):
            self.assertFalse(outbound.is_public_url(url), url)
        for url in ('https://feed.example.com', 'http://feed.example.com/v1', 'https://8.8.8.8/'):
            self.assertTrue(outbound.is_public_url(url), url)


class SocketCheckTest(SimpleTestCase):
    def test_nothing_is_sent_to_an_internal_address(self):
        with _Server() as s:
            for call in (outbound.get, outbound.post, outbound.put, outbound.patch):
                with self.assertRaises(outbound.BlockedAddress):
                    call(s.url)
            # A name, as DNS pointing inside would be.
            with self.assertRaises(outbound.BlockedAddress):
                outbound.get(s.url.replace('127.0.0.1', 'localhost'))
        self.assertEqual(s.hits, [])

    def test_a_redirect_to_an_internal_address_is_refused(self):
        with _Server() as inside, _Server(location=f'{inside.url}/secret') as outside:
            # Only the first hop counts as public here.
            with patch('apps.core.outbound.is_public_ip', side_effect=[True, False]):
                with self.assertRaises(outbound.BlockedAddress):
                    outbound.get(outside.url)
        self.assertEqual((outside.hits, inside.hits), (['/'], []))

    def test_a_public_address_works(self):
        with _Server() as s, patch('apps.core.outbound.is_public_ip', return_value=True):
            self.assertEqual(outbound.get(f'{s.url}/x', params={'a': 1}).json(), [])
        self.assertEqual(s.hits, ['/x?a=1'])

    def test_the_feed_reader_says_wrong_address(self):
        with _Server() as s, self.assertRaises(PortalError) as ctx:
            fetch_json(f'{s.url}/listings', platform='custom')
        self.assertEqual((ctx.exception.reason, s.hits), ('not_found', []))


class ConnectionTest(TestCase):
    """Rows stored before the form check existed, too."""

    def setUp(self):
        self.owner, self.org = make_developer()
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def connection(self, url):
        return ExternalPlatformConnection.objects.create(
            org=self.org, platform='custom', api_key='k', api_secret='s', base_url=url)

    def test_the_form_refuses_internal_addresses(self):
        url = '/api/v1/inventory/connections/'
        for bad in ('http://localhost:8000', 'http://169.254.169.254/latest', 'https://10.0.0.5'):
            r = self.api.post(url, {'platform': 'custom', 'api_key': 'k', 'base_url': bad}, format='json')
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn('base_url', r.json())
        conn = self.connection('https://feed.example.com')
        self.assertEqual(self.api.patch(f'{url}{conn.pk}/', {'base_url': 'http://127.0.0.1'},
                                        format='json').status_code, 400)
        self.assertEqual(self.api.patch(f'{url}{conn.pk}/', {'base_url': ''}, format='json').status_code, 200)

    def test_connection_test_sync_and_delivery_do_not_reach_inside(self):
        with _Server() as s:
            conn = self.connection(s.url)
            r = self.api.post(f'/api/v1/inventory/connections/{conn.pk}/test/').json()
            self.assertEqual((r['status'], r['code']), ('error', 'inventory.portal_not_found'))
            sync_external_platform.apply(args=[str(conn.pk)])
            conn.refresh_from_db()
            self.assertEqual(conn.sync_status, 'error')
            dispatch_delta_to_platform.apply(args=[str(conn.pk), 'p', 'h161', {'price': 1}])
            record = WebhookDeliveryRecord.objects.get(connection=conn)
            self.assertEqual((record.status, record.attempt_count), ('failed', 1))
        self.assertEqual(s.hits, [])
