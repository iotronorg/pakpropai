"""Codes by email: the backup for WhatsApp, only for an address the person verified."""
import re

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core import outbox
from apps.core.models import OutboxMessage
from apps.users.models import OTPCode, User
from tests.factories import make_user
from tests.test_runtime import LOCMEM

A = '/api/v1/auth/'
PHONE, EMAIL, PASSWORD = '+923001112244', 'sara@mail.example', 'S3cure!pass99'


@override_settings(CACHES=LOCMEM, EMAIL_HOST='smtp.test',
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EmailCodeTest(TestCase):

    def setUp(self):
        cache.clear()
        self.user = make_user(phone=PHONE, name='Sara', email=EMAIL)
        self.user.set_password(PASSWORD)
        self.user.verified_email = EMAIL
        self.user.save()
        self.anon = APIClient()
        self.me = APIClient()
        self.me.force_authenticate(self.user)

    def post(self, path, client=None, **data):
        return (client or self.anon).post(A + path, data, format='json')

    def emailed(self):
        """Deliver what is queued; the code in the newest email."""
        for pk in OutboxMessage.objects.filter(kind='email.otp', status='pending').values_list('pk', flat=True):
            outbox.dispatch(pk)
        return re.search(r'\d{6}', mail.outbox[-1].body).group() if mail.outbox else None

    def unverify(self):
        User.objects.filter(pk=self.user.pk).update(verified_email='')
        self.user.refresh_from_db()

    # ── signing in ──
    def test_sign_in(self):
        self.assertEqual(self.post('otp/send/', phone=PHONE, channel='email').status_code, 200)
        code = self.emailed()
        self.assertEqual(mail.outbox[-1].to, [EMAIL])
        self.assertFalse(OutboxMessage.objects.filter(kind='whatsapp.otp').exists())
        self.assertEqual(OutboxMessage.objects.get(kind='email.otp').payload, '{}')      # wiped once sent
        r = self.post('otp/verify/', phone=PHONE, code=code, channel='email')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('access_token', r.cookies)
        self.assertEqual(self.post('otp/verify/', phone=PHONE, code=code, channel='email').status_code, 400)

    def test_same_answer_when_nothing_is_sent(self):
        known = self.post('otp/send/', phone=PHONE, channel='email')
        OutboxMessage.objects.all().delete()
        self.unverify()
        cache.clear()
        unverified = self.post('otp/send/', phone=PHONE, channel='email')
        unknown = self.post('otp/send/', phone='+923009998877', channel='email')
        for r in (unverified, unknown):
            self.assertEqual((r.status_code, r.data['message']), (known.status_code, known.data['message']))
        self.assertFalse(OutboxMessage.objects.exists())
        self.assertFalse(User.objects.filter(phone='+923009998877').exists())

    def test_hourly_limit_is_not_revealed(self):
        for _ in range(10):
            OTPCode.objects.create(phone=PHONE, purpose='email_login', expires_at='2030-01-01T00:00Z')
        self.assertEqual(self.post('otp/send/', phone=PHONE, channel='email').status_code, 200)
        self.assertFalse(OutboxMessage.objects.exists())

    def test_channels_do_not_mix(self):
        self.post('otp/send/', phone=PHONE, channel='email')
        code = self.emailed()
        self.assertEqual(self.post('otp/verify/', phone=PHONE, code=code).status_code, 400)

    def test_changed_address_ends_the_code(self):
        self.post('otp/send/', phone=PHONE, channel='email')
        code = self.emailed()
        self.me.patch(A + 'me/', {'email': 'other@mail.example'}, format='json')
        self.assertFalse(self.me.get(A + 'me/').data['email_verified'])
        self.assertEqual(self.post('otp/verify/', phone=PHONE, code=code, channel='email').status_code, 400)

    def test_deactivated_account_gets_nothing(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.post('otp/send/', phone=PHONE, channel='email').status_code, 200)
        self.assertFalse(OutboxMessage.objects.exists())

    def test_emailed_code_does_not_claim_invitations(self):
        from unittest.mock import patch
        self.post('otp/send/', phone=PHONE, channel='email')
        with patch('apps.users.views._claim_invites') as claim:
            self.assertEqual(self.post('otp/verify/', phone=PHONE, code=self.emailed(), channel='email').status_code, 200)
        claim.assert_not_called()

    def test_registration_codes_stay_on_whatsapp(self):
        for purpose in ('registration_verify', 'org_registration'):
            cache.clear()
            r = self.post('otp/send/', phone=PHONE, channel='email', purpose=purpose)
            self.assertEqual(r.status_code, 400, purpose)

    def test_email_has_its_own_limit(self):
        from unittest.mock import patch
        from apps.core.throttles import OtpSendThrottle
        with patch.object(OtpSendThrottle, 'THROTTLE_RATES', {**OtpSendThrottle.THROTTLE_RATES, 'otp_send': '3/hour'}):
            for _ in range(3):
                self.post('otp/send/', phone=PHONE)
            self.assertEqual(self.post('otp/send/', phone=PHONE).status_code, 429)
            self.assertEqual(self.post('otp/send/', phone=PHONE, channel='email').status_code, 200)

    @override_settings(EMAIL_HOST='')
    def test_no_mail_server(self):
        for path in ('otp/send/', 'password/reset/request/'):
            r = self.post(path, phone=PHONE, channel='email')
            self.assertEqual((r.status_code, r.json()['error_info']['code']), (409, 'auth.email_unavailable'))

    # ── password reset ──
    def test_password_reset(self):
        self.assertEqual(self.post('password/reset/request/', phone=PHONE, channel='email').status_code, 200)
        code = self.emailed()
        self.assertEqual(self.post('otp/verify/', phone=PHONE, code=code, channel='email').status_code, 400)
        r = self.post('password/reset/confirm/', phone=PHONE, code=code, new_password='N3w!pass2027', channel='email')
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('N3w!pass2027'))

    # ── verifying the address ──
    def test_verify_address(self):
        self.unverify()
        self.assertFalse(self.me.get(A + 'me/').data['email_verified'])
        r = self.post('me/email/send-code/', self.me, current_password='wrong')
        self.assertEqual((r.status_code, r.json()['error_info']['code']), (400, 'auth.password_wrong'))
        self.assertFalse(OutboxMessage.objects.exists())
        self.assertEqual(self.post('me/email/send-code/', self.me, current_password=PASSWORD).status_code, 200)
        self.assertEqual(self.post('me/email/verify/', self.me, code=self.emailed()).status_code, 200)
        self.assertTrue(self.me.get(A + 'me/').data['email_verified'])

    def test_code_sent_to_an_earlier_address_does_not_verify_the_new_one(self):
        self.unverify()
        self.post('me/email/send-code/', self.me, current_password=PASSWORD)
        code = self.emailed()
        self.me.patch(A + 'me/', {'email': 'victim@mail.example'}, format='json')
        self.assertEqual(self.post('me/email/verify/', self.me, code=code).status_code, 400)
        self.user.refresh_from_db()
        self.assertFalse(self.user.email_verified)

    def test_needs_password_and_address(self):
        self.user.set_unusable_password()
        self.user.save()
        r = self.post('me/email/send-code/', self.me, current_password='x')
        self.assertEqual(r.json()['error_info']['code'], 'auth.password_not_set')
        self.user.email = ''
        self.user.save()
        r = self.post('me/email/send-code/', self.me, current_password='x')
        self.assertEqual(r.json()['error_info']['code'], 'auth.email_missing')
        self.assertEqual(self.post('me/email/send-code/', current_password='x').status_code, 401)
