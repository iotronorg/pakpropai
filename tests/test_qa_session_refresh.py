"""
QA-BE-037: two tabs refreshing at the same moment signed the person out everywhere.

The access cookie is shared by every tab and expires for all of them at once; when a laptop wakes, each tab
refetches and each sends the same refresh cookie. The first refresh rotates it (the old one is blacklisted);
the others were refused *and* answered with cookie deletions, which wiped the winner's new cookies.

A refresh token that was superseded seconds ago by a rotation of a still-live session is now answered
``auth.refresh_superseded`` with no cookie change; the browser holds the newer cookies. Anything else
(old reuse, signed out, ended elsewhere, forged) keeps the old answer: 401 and cleared cookies.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from apps.users.models import UserSession
from tests.factories import make_user

V1 = '/api/v1'
PASSWORD = 'S3cure!pass99'


class ConcurrentRefreshTest(TestCase):
    def setUp(self):
        self.person = make_user(phone='+923001112233')
        self.person.set_password(PASSWORD)
        self.person.save()
        self.tab_a = APIClient()
        r = self.tab_a.post(f'{V1}/auth/login/', {'identifier': '+923001112233', 'password': PASSWORD}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.r1 = self.tab_a.cookies['refresh_token'].value

    def tab_with(self, raw):
        c = APIClient()
        c.cookies['refresh_token'] = raw
        return c

    def assert_cleared(self, r):
        self.assertEqual(r.status_code, 401)
        self.assertIn('refresh_token', r.cookies)
        self.assertEqual(r.cookies['refresh_token']['max-age'], 0)

    def test_loser_of_a_concurrent_refresh_leaves_the_cookies_alone(self):
        self.assertEqual(self.tab_a.post(f'{V1}/auth/token/refresh/').status_code, 200)   # winner: R1 -> R2
        r = self.tab_with(self.r1).post(f'{V1}/auth/token/refresh/')                    # loser, sent R1
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.data.get('code'), 'auth.refresh_superseded')
        self.assertEqual(r.json().get('code'), 'auth.refresh_superseded')   # what the web client reads
        self.assertNotIn('refresh_token', r.cookies)
        self.assertNotIn('access_token', r.cookies)
        # The session goes on with the winner's cookie.
        self.assertEqual(self.tab_a.post(f'{V1}/auth/token/refresh/').status_code, 200)
        self.assertEqual(self.tab_a.get(f'{V1}/auth/me/').status_code, 200)

    def test_superseded_answer_issues_nothing(self):
        self.tab_a.post(f'{V1}/auth/token/refresh/')
        r = self.tab_with(self.r1).post(f'{V1}/auth/token/refresh/')
        self.assertFalse(r.cookies)

    def test_reuse_after_the_grace_window_is_refused_and_cleared(self):
        self.tab_a.post(f'{V1}/auth/token/refresh/')
        BlacklistedToken.objects.filter(token__jti__isnull=False).update(
            blacklisted_at=timezone.now() - timedelta(minutes=5))
        r = self.tab_with(self.r1).post(f'{V1}/auth/token/refresh/')
        self.assert_cleared(r)
        self.assertEqual(r.data.get('code'), 'auth.refresh_invalid')

    def test_signed_out_token_is_refused_and_cleared(self):
        self.assertEqual(self.tab_a.post(f'{V1}/auth/logout/').status_code, 200)
        self.assert_cleared(self.tab_with(self.r1).post(f'{V1}/auth/token/refresh/'))

    def test_session_ended_elsewhere_is_refused_and_cleared(self):
        self.tab_a.post(f'{V1}/auth/token/refresh/')
        UserSession.objects.filter(user=self.person).update(ended_at=timezone.now())
        self.assert_cleared(self.tab_with(self.r1).post(f'{V1}/auth/token/refresh/'))

    def test_forged_token_is_refused_and_cleared(self):
        self.tab_a.post(f'{V1}/auth/token/refresh/')
        head, body, _sig = self.r1.split('.')
        r = self.tab_with(f'{head}.{body}.AAAA').post(f'{V1}/auth/token/refresh/')
        self.assert_cleared(r)
        self.assertEqual(r.data.get('code'), 'auth.refresh_invalid')

    def test_access_token_in_the_refresh_cookie_is_not_superseded(self):
        access = self.tab_a.cookies['access_token'].value
        self.tab_a.post(f'{V1}/auth/token/refresh/')
        self.assert_cleared(self.tab_with(access).post(f'{V1}/auth/token/refresh/'))
