"""
QA-BE-038: ordinary refusals blocked a whole address from the API for five minutes.

``security_exception_handler`` counted every DRF 401/403 as an "authentication failure"; three in a minute
blocked the client address from every API path, the token refresh included (429), for five minutes. A wrong
password (plain 401 response) and a wrong code (``ApiError``) were never counted, so the block did not protect
sign-in, which has its own limits. What it did catch:

* the access cookie lapsing every 15 minutes: a page's parallel requests all answer 401 before the refresh;
* a session signed out elsewhere, a one-page link, a second factor still due;
* a permission refusal, a stale CSRF token.

So a signed-in person on a public address lost the API for five minutes whenever their cookie lapsed, and
everyone behind the same office address with them. Now only a presented token that is not genuine (forged,
tampered) counts, plus the threat detector's hits (unchanged).
"""
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.security.rate_limiter import ConsecutiveAuthFailureLimiter
from apps.users.models import UserSession
from tests.factories import make_membership, make_org, make_user
from tests.test_runtime import LOCMEM

V1 = '/api/v1'
OFFICE = '81.2.69.142'          # a public address (the documentation ranges count as private and are exempt)
PASSWORD = 'S3cure!pass99'


@override_settings(CACHES=LOCMEM)
class OrdinaryRefusalsDoNotBlockTest(TestCase):
    def setUp(self):
        cache.clear()
        self.person = make_user(phone='+923001110001')
        self.person.set_password(PASSWORD)
        self.person.save()

    def client_at(self, ip=OFFICE):
        return APIClient(REMOTE_ADDR=ip)

    def sign_in(self, c, phone='+923001110001'):
        r = c.post(f'{V1}/auth/login/', {'identifier': phone, 'password': PASSWORD}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        return c

    def assert_not_blocked(self):
        self.assertFalse(ConsecutiveAuthFailureLimiter.is_blocked(OFFICE))

    def test_lapsed_access_cookie_then_refresh(self):
        c = self.sign_in(self.client_at())
        del c.cookies['access_token']                       # the browser drops it after 15 minutes
        for path in ('auth/me/', 'notifications/', 'auth/sessions/', 'leads/'):
            self.assertEqual(c.get(f'{V1}/{path}').status_code, 401)
        self.assert_not_blocked()
        self.assertEqual(c.post(f'{V1}/auth/token/refresh/').status_code, 200)
        self.assertEqual(c.get(f'{V1}/auth/me/').status_code, 200)

    def test_a_colleague_behind_the_same_address_is_not_locked_out(self):
        for _ in range(5):
            self.assertEqual(self.client_at().get(f'{V1}/auth/me/').status_code, 401)   # signed-out visitors
        colleague = make_user(phone='+923001110002')
        colleague.set_password(PASSWORD)
        colleague.save()
        self.sign_in(self.client_at(), '+923001110002')

    def test_session_signed_out_elsewhere(self):
        c = self.sign_in(self.client_at())
        from apps.users import sessions                      # "sign out everywhere" from another device
        sessions.end(UserSession.objects.filter(user=self.person))
        for _ in range(4):
            self.assertEqual(c.get(f'{V1}/auth/me/').status_code, 401)
        self.assert_not_blocked()

    def test_permission_refusals(self):
        org = make_org()
        make_membership(self.person, org, role='viewer')
        c = self.sign_in(self.client_at())
        codes = [c.get(f'{V1}/security/events/').status_code for _ in range(4)]   # platform security: admins only
        self.assertTrue(all(code == 403 for code in codes), codes)
        self.assert_not_blocked()
        self.assertEqual(c.get(f'{V1}/auth/me/').status_code, 200)

    def test_stale_csrf_token(self):
        c = APIClient(REMOTE_ADDR=OFFICE, enforce_csrf_checks=True)
        self.sign_in(c)
        for _ in range(4):
            r = c.post(f'{V1}/auth/sessions/', {}, format='json', HTTP_X_CSRFTOKEN='stale')
            self.assertEqual(r.status_code, 403)
        self.assert_not_blocked()

    # ── still blocked ────────────────────────────────────────────────────────

    def test_forged_tokens_still_block(self):
        token = AccessToken.for_user(self.person)
        head, body, _sig = str(token).split('.')
        c = self.client_at()
        for _ in range(3):
            c.get(f'{V1}/auth/me/', HTTP_AUTHORIZATION=f'Bearer {head}.{body}.AAAA')
        self.assertTrue(ConsecutiveAuthFailureLimiter.is_blocked(OFFICE))
        self.assertEqual(self.client_at().get(f'{V1}/auth/me/').status_code, 429)

    def test_genuine_but_expired_token_does_not_block(self):
        token = AccessToken.for_user(self.person)
        token.set_exp(lifetime=-timedelta(minutes=1))
        c = self.client_at()
        for _ in range(4):
            self.assertEqual(c.get(f'{V1}/auth/me/', HTTP_AUTHORIZATION=f'Bearer {token}').status_code, 401)
        self.assert_not_blocked()

    def test_wrong_api_keys_still_block(self):
        c = self.client_at()
        for i in range(3):
            self.assertEqual(c.get(f'{V1}/external/leads/', HTTP_AUTHORIZATION=f'Bearer rtk_guess{i}').status_code, 401)
        self.assertTrue(ConsecutiveAuthFailureLimiter.is_blocked(OFFICE))

    def test_threat_detector_hits_still_block(self):
        c = self.client_at()
        for _ in range(3):
            c.get(f'{V1}/properties/', {'q': "1 union select password from users"})
        self.assertTrue(ConsecutiveAuthFailureLimiter.is_blocked(OFFICE))
