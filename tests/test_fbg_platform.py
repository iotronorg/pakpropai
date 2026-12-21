"""FBG-004 / 027 / 028 — markets read API, OpenAPI guard, cookie domain and WebSocket origins."""
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from tests.test_runtime import LOCMEM


@override_settings(CACHES=LOCMEM)
class MarketApiTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_list_is_public_and_cacheable(self):
        r = APIClient().get('/api/v1/markets/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('max-age=3600', r['Cache-Control'])
        codes = {m['code'] for m in r.json()['results']}
        self.assertTrue({'PK', 'AE', 'GB', 'US', 'CA'} <= codes)

    def test_detail_conventions(self):
        ae = APIClient().get('/api/v1/markets/ae/').json()
        self.assertEqual((ae['rent_period'], ae['rent_cheques'], ae['phone']['country_code']), ('year', True, '+971'))
        self.assertEqual({f['kind'] for f in ae['licence']['fields']}, {'permit', 'agent', 'org'})
        self.assertFalse(ae['licence']['required_for_publish'])
        self.assertIn('ar', ae['languages'])
        pk = APIClient().get('/api/v1/markets/PK/').json()
        self.assertEqual((pk['number_format']['grouping'], pk['rent_period'], pk['default_currency']),
                         ('lakh_crore', 'month', 'PKR'))
        self.assertTrue(pk['disclaimers']['price_context'] and pk['disclaimers']['ai'])
        with self.settings(LICENCE_REQUIRED_MARKETS=['AE']):
            self.assertTrue(APIClient().get('/api/v1/markets/AE/').json()['licence']['required_for_publish'])
        self.assertEqual(APIClient().get('/api/v1/markets/ZZ/').status_code, 404)
        self.assertEqual(APIClient().get('/api/v1/markets/toolong/').status_code, 404)


class DeployConfigTest(SimpleTestCase):
    @override_settings(AUTH_COOKIE_DOMAIN='.example.com')
    def test_auth_cookies_share_the_domain(self):
        from rest_framework.response import Response
        from apps.users.views import _clear_auth_cookies, _set_auth_cookies
        r = Response()
        _set_auth_cookies(r, 'a', 'b', role='agent')
        self.assertEqual({r.cookies[n]['domain'] for n in ('access_token', 'refresh_token', 'user_role')},
                         {'.example.com'})
        r = Response()
        _clear_auth_cookies(r)
        self.assertEqual(r.cookies['access_token']['domain'], '.example.com')

    @override_settings(ALLOWED_HOSTS=['api.example.com'],
                       CORS_ALLOWED_ORIGINS=['https://app.example.com'])
    def test_ws_accepts_the_web_app_origin(self):
        from urllib.parse import urlparse
        from apps.core.ws_origin import WebAppOriginValidator
        v = WebAppOriginValidator(lambda *a: None)
        self.assertTrue(v.valid_origin(urlparse('https://app.example.com')))
        self.assertTrue(v.valid_origin(urlparse('https://api.example.com')))
        self.assertFalse(v.valid_origin(urlparse('https://evil.example.org')))



class ReleaseGuardTest(TestCase):
    def test_release_check_schema_and_cors(self):
        from apps.core.release_checks import check_settings
        with self.settings(ENVIRONMENT='production', OPENAPI_SCHEMA_PUBLIC=True):
            codes = {f.code: f.level for f in check_settings('production')}
        self.assertEqual(codes['settings.OPENAPI_SCHEMA_PUBLIC'], 'warn')
        with self.settings(ENVIRONMENT='staging', OPENAPI_SCHEMA_PUBLIC=True):
            codes = {f.code: f.level for f in check_settings('staging')}
        self.assertNotIn('settings.OPENAPI_SCHEMA_PUBLIC', codes)                 # public on staging is fine
        with self.settings(ENVIRONMENT='production', FRONTEND_URL='https://app.x.com', CORS_ALLOWED_ORIGINS=[]):
            codes = {f.code: f.level for f in check_settings('production')}
        self.assertEqual(codes['settings.CORS_ALLOWED_ORIGINS'], 'fail')
