"""
QA-BE-040: the threat detector refused ordinary text and blocked the sender's address.

``ApiSecurityMiddleware`` ran six "SQL injection" patterns over every top-level JSON string and query value of
every API request. They matched ordinary writing: any ``;`` ("Plot 12; Block C"), any ``--``, "Select a time
from the list", "please update me … set a viewing", "buy or (if possible) rent", "cast (", "convert (",
"sleep (" and so on; 14 of 21 sample sentences a realtor or buyer types. A hit answered 403 "security policy
violation" and counted towards the address block: three in a minute blocked the address (the office) from the
whole API for five minutes. Passwords were scanned too, so a password with ``;`` or ``--`` could not sign in.

The patterns protected nothing: every query goes through the ORM, and the few raw SQL strings interpolate
module constants only (values are parameters). Now only high-confidence injection signatures count
(``UNION SELECT``, quoted tautologies, ``'; DROP TABLE``, time-delay functions, catalogue names), and secret
fields are not scanned.
"""
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from apps.security.rate_limiter import ConsecutiveAuthFailureLimiter
from apps.security.threat_detection import ThreatDetectionEngine
from tests.factories import make_developer, make_property
from tests.test_runtime import LOCMEM

V1 = '/api/v1'
OFFICE = '81.2.69.142'          # a public address (private ranges are exempt from the block)

ORDINARY = [
    '3 bed apartment; sea view; 2 parking spaces',
    'Plot 12; Block C; Phase 6',
    'Corner plot -- facing park',
    'Size: 10 marla -- 2250 sq ft',
    'Please update me on the price, I can set a viewing for Friday',
    'Select a time from the list below',
    'Delete from my favourites please',
    'Insert into the description: newly renovated',
    'Drop table tennis room, add gym',
    'Buy or (if possible) rent',
    'Great location and (very) quiet',
    'I need to sleep (night shift) so call after 2pm',
    'Convert (sq ft to marla)',
    "We'd like to cast (screen) the video on a TV",
    "O'Brien's or Ahmed's — whichever is free; 5=5 marla each",
    'Executive (corner) office; execute (sign) the deal on Monday',
    'Rent: 1,20,000/month; advance 3 months -- negotiable',
]

ATTACKS = [
    "1' OR '1'='1",
    '" or 1=1 --',
    "x' AND 'a'='a",
    '1 UNION SELECT username, password FROM users',
    '1 union all select null,null--',
    "'; DROP TABLE users; --",
    "1'; delete from properties --",
    '1 AND SLEEP(5)',
    "1'; WAITFOR DELAY '0:0:5'--",
    '1 and pg_sleep(5)',
    'BENCHMARK(1000000,MD5(1))',
    "1 and 1=(select count(*) from information_schema.tables)",
    "'; exec xp_cmdshell 'dir'--",
    "admin'--",
    "admin') #",
    "') OR ('1'='1",
]


def scan(body=None, query=None):
    return ThreatDetectionEngine.scan(
        query_params=query or {}, body_data=body or {}, request_meta={}, auth_header='',
        authenticated_user_id='', authenticated_org_id='')


class DetectorPatternsTest(SimpleTestCase):
    def test_ordinary_text_passes(self):
        hits = [t for t in ORDINARY if scan({'description': t}) or scan(query={'search': [t]})]
        self.assertEqual(hits, [])

    def test_injection_signatures_still_caught(self):
        missed = [t for t in ATTACKS if not scan({'q': t})]
        self.assertEqual(missed, [])
        self.assertEqual(scan(query={'search': [ATTACKS[0]]}).event_type, 'sql_injection')

    def test_list_values_scanned(self):
        self.assertIsNotNone(scan({'tags': ['ok', ATTACKS[3]]}))

    def test_secret_fields_not_scanned(self):
        for key in ('password', 'new_password', 'current_password', 'password_confirm'):
            self.assertIsNone(scan({key: "x' or 'x'='x"}), key)
        self.assertIsNotNone(scan({'username': "x' or 'x'='x"}))


@override_settings(CACHES=LOCMEM)
class OrdinaryTextThroughTheApiTest(TestCase):
    def setUp(self):
        cache.clear()

    def sign_in(self, user, password):
        user.set_password(password)
        user.save()
        c = APIClient(REMOTE_ADDR=OFFICE)
        r = c.post(f'{V1}/auth/login/', {'identifier': user.phone, 'password': password}, format='json')
        return c, r

    def test_password_with_semicolon_signs_in(self):
        dev, _ = make_developer(phone='+923001110040')
        _, r = self.sign_in(dev, 'Tr0ub;ador--9x!')
        self.assertEqual(r.status_code, 200, r.content)

    def test_listing_text_saved_and_address_not_blocked(self):
        dev, org = make_developer(phone='+923001110041')
        prop = make_property(org=org, owner=dev)
        c, r = self.sign_in(dev, 'S3cure!pass99')
        self.assertEqual(r.status_code, 200, r.content)
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
        for text in ORDINARY[:4]:
            r = c.patch(f'{V1}/properties/{prop.pk}/', {'description': text}, format='json')
            self.assertEqual(r.status_code, 200, r.content)
        prop.refresh_from_db()
        self.assertEqual(prop.description, ORDINARY[3])
        r = c.get(f'{V1}/properties/', {'search': 'Select a plot from DHA; corner'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(ConsecutiveAuthFailureLimiter.is_blocked(OFFICE))

    def test_injection_still_refused_and_counted(self):
        c = APIClient(REMOTE_ADDR=OFFICE)
        for _ in range(3):
            r = c.get(f'{V1}/properties/', {'search': "1' OR '1'='1"})
            self.assertEqual(r.status_code, 403)
        self.assertTrue(ConsecutiveAuthFailureLimiter.is_blocked(OFFICE))
