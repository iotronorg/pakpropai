"""
QA engagement 2026-12-15, regression tests for auth defects found in the production audit:

- QA-BE-001: OTP throttles keyed on the raw phone text; "+92 300…", "92300…" and "+92-300…" are one
  number to the serializer but three separate limits. A JSON list body made the throttle raise (500).
- QA-BE-002: OTP attempts were read, then incremented after the comparison, so parallel guesses all
  passed the five-attempt limit.
- QA-BE-003: password reset handed a deactivated account a new session.
"""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.throttles import LoginAccountThrottle, LoginIPThrottle, OtpDailyThrottle, OtpSendThrottle
from apps.users.models import OTPCode, User
from apps.users.services import OTPService

PHONE = '+923001234567'
AUTH = '/api/v1/auth'
PUBLIC_REFERRAL = '/public/referral/convert/'   # read request.data.get() unvalidated: 500 before


class OtpThrottleKeyTest(TestCase):                                              # QA-BE-001
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def tearDown(self):
        cache.clear()

    def test_formatting_variants_share_one_limit(self):
        variants = ['+923001234567', '923001234567', '+92 300 1234567', '+92-300-1234567']
        with patch.object(OtpSendThrottle, 'THROTTLE_RATES', {'otp_send': '3/hour'}), \
                patch.object(OtpDailyThrottle, 'THROTTLE_RATES', {'otp_daily': '100/day'}), \
                patch('apps.notifications.delivery.enqueue_otp'):
            codes = [self.client.post(f'{AUTH}/otp/send/', {'phone': v}, format='json').status_code
                     for v in variants]
        self.assertEqual(codes[:3], [200, 200, 200])
        self.assertEqual(codes[3], 429)

    def test_list_body_is_a_client_error_not_a_crash(self):
        for path in ('otp/send/', 'otp/verify/', 'login/', 'password/reset/request/', 'password/reset/confirm/'):
            r = self.client.post(f'{AUTH}/{path}', [], format='json')
            self.assertLess(r.status_code, 500, path)
            self.assertGreaterEqual(r.status_code, 400, path)

    def test_login_throttle_ignores_non_text_identifier(self):
        with patch.object(LoginAccountThrottle, 'THROTTLE_RATES', {'login_account': '20/hour'}), \
                patch.object(LoginIPThrottle, 'THROTTLE_RATES', {'login_ip': '100/hour'}):
            r = self.client.post(f'{AUTH}/login/', {'identifier': ['x'], 'password': 'y'}, format='json')
        self.assertEqual(r.status_code, 400)


class OtpAttemptRaceTest(TestCase):                                             # QA-BE-002
    def test_stale_read_cannot_exceed_attempt_limit(self):
        """A request that read the row before the fifth wrong guess landed must still be refused."""
        otp = OTPService.issue(PHONE)
        OTPCode.objects.filter(pk=otp.pk).update(attempts=OTPCode.MAX_ATTEMPTS)
        with patch.object(OTPCode, 'is_valid', return_value=True):           # what the stale request saw
            with self.assertRaises(ValueError):
                OTPService.verify(PHONE, otp.code)
        self.assertFalse(OTPCode.objects.get(pk=otp.pk).is_used)

    def test_each_check_spends_an_attempt(self):
        otp = OTPService.issue(PHONE)
        for _ in range(OTPCode.MAX_ATTEMPTS):
            with self.assertRaises(ValueError):
                OTPService.verify(PHONE, '000000' if otp.code != '000000' else '111111')
        with self.assertRaises(ValueError):
            OTPService.verify(PHONE, otp.code)                               # right code, no attempts left

    def test_right_code_within_limit_still_works_once(self):
        otp = OTPService.issue(PHONE)
        with self.assertRaises(ValueError):
            OTPService.verify(PHONE, '000000' if otp.code != '000000' else '111111')
        self.assertTrue(OTPService.verify(PHONE, otp.code).is_used)
        with self.assertRaises(ValueError):
            OTPService.verify(PHONE, otp.code)


class PasswordResetDeactivatedTest(TestCase):                                   # QA-BE-003
    def setUp(self):
        cache.clear()
        self.user = User.objects.create(phone=PHONE, is_active=False)
        self.user.set_password('Old-pass-123!')
        self.user.save()

    def test_reset_refused_without_session(self):
        otp = OTPService.issue(PHONE, purpose='password_reset')
        r = APIClient().post(f'{AUTH}/password/reset/confirm/',
                             {'phone': PHONE, 'code': otp.code, 'new_password': 'N3w-strong-pass!'}, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error_info']['code'], 'auth.account_deactivated')
        self.assertNotIn('access_token', r.cookies)
        self.assertNotIn('refresh_token', r.cookies)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Old-pass-123!'))


class WebhookShapeTest(TestCase):                                               # QA-BE-004
    """Unsigned junk on the public webhook is a 400, never a 500 (it is parsed before the signature check)."""

    def setUp(self):
        cache.clear()

    def test_non_object_payloads_refused(self):
        import json
        bodies = ([], 'x', 1, None, {'entry': 'x'}, {'entry': [1]}, {'entry': [{'changes': [1]}]},
                  {'entry': [{'changes': [{'value': []}]}]},
                  {'entry': [{'changes': [{'value': {'metadata': []}}]}]},
                  {'entry': [{'changes': [{'value': {'metadata': {'phone_number_id': ['a']}}}]}]})
        for body in bodies:
            r = APIClient().post('/api/v1/whatsapp/webhook/', data=json.dumps(body), content_type='application/json',
                                 HTTP_X_HUB_SIGNATURE_256='sha256=00')
            self.assertEqual(r.status_code, 400, body)

    def test_well_formed_unsigned_payload_still_403(self):
        import json
        body = {'entry': [{'changes': [{'value': {'metadata': {'phone_number_id': 'x'}}}]}]}
        r = APIClient().post('/api/v1/whatsapp/webhook/', data=json.dumps(body), content_type='application/json',
                             HTTP_X_HUB_SIGNATURE_256='sha256=00')
        self.assertEqual(r.status_code, 403)


class ObjectBodyTest(TestCase):                                                 # QA-BE-005
    """Every operation takes a JSON object; any other JSON body is a 400 before view code runs."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create(phone='+923001234500', role='client')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_non_object_json_refused(self):
        import json
        for body in ([], [{'a': 1}], '"x"', '1', 'null'):
            raw = body if isinstance(body, str) else json.dumps(body)
            for method, path in (('patch', '/api/v1/auth/me/'), ('post', '/api/v1/auth/password/change/'),
                                 ('post', '/api/v1/enquiries/'), ('post', PUBLIC_REFERRAL)):
                r = getattr(self.client, method)(path, data=raw, content_type='application/json')
                self.assertEqual(r.status_code, 400, (method, path, body))

    def test_object_json_still_parsed(self):
        r = self.client.patch('/api/v1/auth/me/', {'name': 'QA Name'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, 'QA Name')


class HugeIntegerParamTest(TestCase):                                           # QA-BE-007
    """An offset or id beyond Postgres bigint is a 400, not a DataError (500)."""

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(User.objects.create(phone='+923001234501', role='client'))

    def test_offset_out_of_range(self):
        for value in ('99999999999999999999', '9223372036854775807'):
            r = self.client.get('/api/v1/notifications/', {'offset': value})
            self.assertEqual(r.status_code, 400, value)

    def test_unbounded_int_param_rejects_beyond_bigint(self):
        from rest_framework.exceptions import ValidationError
        from apps.core.query_params import int_param, limit_offset
        with self.assertRaises(ValidationError):
            int_param({'min_price': '99999999999999999999'}, 'min_price')
        self.assertEqual(int_param({'min_price': '5,000,000'}, 'min_price'), 5000000)
        self.assertEqual(limit_offset({'offset': '1000'}), (50, 1000))


class FuzzFindingsTest(TestCase):                                               # QA-BE-008, QA-BE-009
    """Inputs the API fuzzer turned into 500s; each must be a 400 now."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create(phone='+923001234502', role='client')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_nul_in_query_path_and_json(self):
        anon = APIClient()
        self.assertEqual(anon.get('/api/v1/public/listings/search/', {'q': 'a\x00b'}).status_code, 400)
        self.assertEqual(anon.get('/api/v1/public/listings/search/?q=a%00b').status_code, 400)
        r = self.client.patch('/api/v1/auth/me/', data='{"name": "a\\u0000b"}', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        r = self.client.patch('/api/v1/auth/me/', data='{"name": "a\\\\u0000b"}', content_type='application/json')
        self.assertEqual(r.status_code, 200)                     # a literal backslash-u0000 is ordinary text

    def test_invalid_uuid_filter(self):
        for value in ('abc', '-1', '1e400'):
            r = self.client.get('/api/v1/payments/return/', {'deal_id': value})
            self.assertEqual(r.status_code, 400, value)

    def test_wrong_types_in_body(self):
        cases = [('/api/v1/notifications/mark-read/', {'ids': 1}), ('/api/v1/notifications/mark-read/', {'ids': ['a']}),
                 ('/api/v1/verification/fraud-check/', {'query': 1}),
                 ('/public/referral/convert/', {'ref': {'x': 1}, 'phone': 1})]
        for path, body in cases:
            r = self.client.post(path, body, format='json')
            self.assertEqual(r.status_code // 100, 4, (path, body, r.status_code))
            self.assertNotEqual(r.status_code, 404, path)
        r = APIClient().post('/api/v1/auth/mfa/totp/setup/', {'mfa_token': 1}, format='json')   # anonymous enrolment
        self.assertEqual(r.status_code // 100, 4, r.status_code)

    def test_valid_ids_still_mark_read(self):
        r = self.client.post('/api/v1/notifications/mark-read/', {'ids': []}, format='json')
        self.assertEqual(r.status_code, 200)

    def test_body_helpers(self):
        from rest_framework.exceptions import ValidationError
        from apps.core.body import text, uuid_list
        self.assertEqual(text({'a': ' x '}, 'a'), 'x')
        self.assertEqual(text({}, 'a', 'd'), 'd')
        self.assertEqual(text({'a': None}, 'a'), '')
        for bad in (1, [], {}):
            with self.assertRaises(ValidationError):
                text({'a': bad}, 'a')
        u = '6f1c2f9e-5b4a-4d8e-9c3a-0a1b2c3d4e5f'
        self.assertEqual(uuid_list({'ids': [u]}, 'ids'), [u])
        for bad in (1, 'x', [1], ['x']):
            with self.assertRaises(ValidationError):
                uuid_list({'ids': bad}, 'ids')
