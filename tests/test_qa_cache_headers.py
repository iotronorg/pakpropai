"""
QA-BE-041: personal API answers carried no Cache-Control.

Apart from a few downloads (exports, PDFs), JSON from the API (the signed-in person, their leads, client
messages, notifications) was sent without ``Cache-Control``. A browser or proxy may keep such a response in
its disk cache, where it survives sign-out on a shared computer (ASVS V14.3: authenticated responses with
sensitive data are not stored). Now every ``/api/`` response that does not choose its own policy is
``private, no-store``; public answers that set ``public, max-age`` keep it.
"""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from tests.factories import make_developer, make_lead
from tests.test_runtime import LOCMEM

V1 = '/api/v1'
PASSWORD = 'S3cure!pass99'


@override_settings(CACHES=LOCMEM)
class PersonalAnswersNotStoredTest(TestCase):
    def setUp(self):
        cache.clear()
        self.dev, self.org = make_developer(phone='+923001110050')
        self.dev.set_password(PASSWORD)
        self.dev.save()
        make_lead(self.dev, org=self.org)

    def assert_no_store(self, r):
        cc = r.get('Cache-Control', '')
        self.assertIn('no-store', cc, f'{r.request["PATH_INFO"]}: {cc!r}')
        self.assertIn('private', cc)

    def test_signed_in_answers(self):
        c = APIClient()
        r = c.post(f'{V1}/auth/login/', {'identifier': self.dev.phone, 'password': PASSWORD}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assert_no_store(r)                                     # the sign-in answer carries the user
        c.credentials(HTTP_X_ORGANIZATION_ID=str(self.org.pk))
        for path in ('auth/me/', 'leads/', 'notifications/', 'auth/sessions/'):
            r = c.get(f'{V1}/{path}')
            self.assertEqual(r.status_code, 200, (path, r.content))
            self.assert_no_store(r)

    def test_errors_too(self):
        r = APIClient().get(f'{V1}/auth/me/')
        self.assertEqual(r.status_code, 401)
        self.assert_no_store(r)
        r = APIClient().get(f'{V1}/properties/', {'search': "1' OR '1'='1"})   # security middleware answer
        self.assertEqual(r.status_code, 403)
        self.assert_no_store(r)

    def test_public_cache_policy_kept(self):
        r = APIClient().get(f'{V1}/markets/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('public', r['Cache-Control'])
        self.assertNotIn('no-store', r['Cache-Control'])
