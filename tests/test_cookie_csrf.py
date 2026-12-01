"""KI-057: the access_token cookie authenticates, and its CSRF check fails with 403 instead of being swallowed."""
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from tests.factories import make_client

URL = '/api/v1/me/preferences/'


class CookieCsrfTest(TestCase):
    def setUp(self):
        self.user = make_client()
        self.token = str(AccessToken.for_user(self.user))

    def _client(self):
        c = APIClient(enforce_csrf_checks=True)
        c.cookies['access_token'] = self.token
        return c

    def test_cookie_authenticates_safe_requests(self):
        self.assertEqual(self._client().get(URL).status_code, 200)

    def test_unsafe_request_without_csrf_token_is_403(self):
        r = self._client().patch(URL, {}, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertIn('CSRF', str(r.data))

    def test_unsafe_request_with_csrf_token_passes(self):
        c = self._client()
        c.cookies['csrftoken'] = 'a' * 32
        r = c.patch(URL, {}, format='json', HTTP_X_CSRFTOKEN='a' * 32, HTTP_REFERER='https://localhost/',
                    secure=False)
        self.assertNotEqual(r.status_code, 403, r.data)

    def test_bearer_header_needs_no_csrf(self):
        c = APIClient(enforce_csrf_checks=True)
        c.credentials(HTTP_AUTHORIZATION=f'Bearer {self.token}')
        self.assertNotEqual(c.patch(URL, {}, format='json').status_code, 403)
