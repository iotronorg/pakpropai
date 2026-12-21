"""
QA-BE-039: the Django admin sign-in had no attempt limit.

``/admin/login/`` is outside ``/api/``, so neither the API's login throttles nor the address block applied. The
password is checked before the second factor, so anyone could guess staff passwords without limit, and the
answer "Enter the code from your authenticator app" confirmed a right guess. Until ``MFA_ENFORCE`` is turned on
(after launch, GO_LIVE_CHECKLIST), a staff account without a second factor was protected by its password alone.

Now wrong sign-ins are counted per account and per address (15 minutes); at the limit the form refuses
before checking the password, with the same answer either way.
"""
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from apps.users.admin_mfa import ACCOUNT_LIMIT, ADDRESS_LIMIT
from tests.factories import make_user
from tests.test_runtime import LOCMEM

LIMITED = 'Too many sign-in attempts'


@override_settings(CACHES=LOCMEM)
class AdminLoginLimitTest(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = make_user(role='admin', is_staff=True, is_superuser=True)   # password 'pw', no second factor

    def post(self, password, ip='81.2.69.142', username=None):
        return Client(REMOTE_ADDR=ip).post('/admin/login/?next=/admin/',
                                           {'username': username or self.staff.phone, 'password': password})

    def test_guessing_one_account_stops_at_the_limit(self):
        for i in range(ACCOUNT_LIMIT):
            r = self.post(f'guess{i}')
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, LIMITED)
        # The right password is refused too, with the same answer: no oracle while locked.
        right = self.post('pw')
        self.assertEqual(right.status_code, 200)
        self.assertContains(right, LIMITED)
        self.assertContains(self.post('wrong-again'), LIMITED)

    def test_the_limit_follows_the_account_across_addresses(self):
        for i in range(ACCOUNT_LIMIT):
            self.post(f'guess{i}', ip=f'81.2.69.{10 + i}')
        self.assertContains(self.post('pw', ip='81.2.70.1'), LIMITED)

    def test_spraying_many_accounts_from_one_address_stops(self):
        for i in range(ADDRESS_LIMIT):
            self.post('pw-guess', username=f'+92300{i:07d}')
        self.assertContains(self.post('pw'), LIMITED)
        # Another address is unaffected (the account itself had no failures).
        self.assertEqual(self.post('pw', ip='81.2.70.2').status_code, 302)

    def test_a_right_sign_in_after_a_few_typos_works_and_resets(self):
        for i in range(ACCOUNT_LIMIT - 1):
            self.post(f'typo{i}')
        self.assertEqual(self.post('pw').status_code, 302)
        for i in range(ACCOUNT_LIMIT - 1):
            self.post(f'typo{i}')
        self.assertEqual(self.post('pw').status_code, 302)

    def test_wrong_codes_count_too(self):
        from apps.users import mfa
        from apps.users.models import MFADevice
        MFADevice.objects.create(user=self.staff, secret=mfa.new_secret(), confirmed_at='2026-01-01T00:00:00Z')
        type(self.staff).objects.filter(pk=self.staff.pk).update(mfa_enabled=True)
        # verify_code has its own lockout (5 wrong codes); the sign-in limit must not let more through.
        for _ in range(ACCOUNT_LIMIT + 2):
            r = Client(REMOTE_ADDR='81.2.69.142').post('/admin/login/', {'username': self.staff.phone, 'password': 'pw',
                                                                          'otp_code': '000000'})
            self.assertEqual(r.status_code, 200)
        self.assertContains(self.post('pw'), LIMITED)
