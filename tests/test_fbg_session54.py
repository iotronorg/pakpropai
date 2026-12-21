"""FBG-164…168 — gaps closed in backend session 54 (frontend session 67)."""
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.ai import copy_checks as C
from apps.ai.evals import offline
from apps.properties.models import Property
from apps.verification.models import DocumentScan, FraudBlacklist, Verification
from apps.verification.services import FraudCheckService, report_steps
from tests.factories import make_developer, make_property, make_user
from tests.test_fbg_session52 import V1, admin, api
from tests.test_listing_assistant import JSON, Base


# ── FBG-164: the listing assistant in the reader's language ──────────────────

class ArabicScriptTest(SimpleTestCase):
    def test_plain(self):
        for text, want in (('أربع غرف', '4 غرف'), ('٥٠٠م٢', '500 sqm'), ('900 ألف درهم', '900000 درهم'),
                           ('بـ٦ غرف', 'ب 6 غرف'), ('چار کمرے', '4 کمرے'), ('نو تعمیر', 'نو تعمیر'), ('نو کمرے', '9 کمرے')):
            self.assertEqual(' '.join(C.plain(text).split()), want, text)
        self.assertEqual(C.plain('Four rooms, 10 marla'), 'Four rooms, 10 marla')

    def test_mentions_joined_words(self):
        self.assertTrue(C.mentions('ويتوفر بالمسبح', ['مسبح']))
        self.assertTrue(C.mentions('شقة وبلكونة', ['بلكونة']))
        self.assertFalse(C.mentions('پارکنگ', ['پارک']))
        self.assertFalse(C.mentions('a pool', ['مسبح']))


class ListingCopyLanguageTest(TestCase):
    def test_suite_covers_three_languages(self):
        result = offline.listing_copy()
        self.assertEqual(result.failures, [])
        langs = [c['lang'] for c in offline.load('listing_copy')]
        self.assertGreaterEqual(min(langs.count(x) for x in ('en', 'ur', 'ar')), 20)


class DescribeLanguageTest(Base):
    REPLY = {'title': 'منزل للبيع في لاهور', 'title_sources': ['city'], 'sentences': [
        {'text': 'يضم المنزل أربع غرف نوم.', 'sources': ['bedrooms']},
        {'text': 'أفضل منزل قريب من المدارس.', 'sources': ['location']}]}

    def post(self, **body):
        with patch(JSON, return_value=self.REPLY) as llm:
            return self.api(self.owner).post(self.url('describe'), body, format='json'), llm

    def test_language_reaches_the_model_and_the_draft_is_checked(self):
        r, llm = self.post(language='ar')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn('Arabic', llm.call_args.args[1]['language'])
        self.assertEqual((r.data['language'], r.data['title']['language'], r.data['removed']), ('ar', 'ar', 1))
        self.assertEqual(r.data['description'], 'يضم المنزل أربع غرف نوم.')
        self.assertEqual(r.data['sentences'][1]['problems'], ['claim_school', 'claim_superlative'])

    def test_fallback_title_says_it_is_english(self):
        with patch.dict(self.REPLY, title='أفضل منزل'):
            r, _ = self.post(language='ar')
        self.assertEqual((r.data['title']['supported'], r.data['title']['language']), (False, 'en'))

    def test_default_and_unknown_language(self):
        r, llm = self.post()
        self.assertEqual((r.data['language'], llm.call_args.args[1]['language']), ('en', 'English'))
        for bad in ('fr', ['ar'], 5):
            r, llm = self.post(language=bad)
            self.assertEqual(r.status_code, 400, bad)
            llm.assert_not_called()

    def test_missing_info_codes(self):
        Property.objects.filter(pk=self.p.pk).update(price=None, price_on_request=False, description='')
        rows = {g['field']: g for g in self.api(self.owner).get(self.url('missing-info')).data['missing']}
        self.assertEqual(rows['price']['code'], 'price_or_on_request')
        self.assertEqual((rows['description']['code'], rows['description']['params']),
                         ('description_short', {'min_chars': 200}))
        self.assertEqual(rows['images']['code'], 'photo_missing')
        self.assertEqual(rows['attributes.possession']['code'], 'attribute_missing')
        self.assertEqual(rows['attributes.possession']['params']['attribute'], 'possession')
        self.assertTrue(all(g['code'] for g in rows.values()))

    def test_licence_code_is_kept(self):
        from rest_framework.exceptions import ErrorDetail
        with patch('apps.properties.lifecycle.publish_problems',
                   return_value={'assigned_agent': ErrorDetail('x', code='licence.agent_required')}):
            rows = self.api(self.owner).get(self.url('missing-info')).data['missing']
        self.assertEqual(rows[0]['code'], 'licence.agent_required')


# ── FBG-165: fraud desk ──────────────────────────────────────────────────────

class FraudDeskTest(TestCase):
    URL = f'{V1}/verification/fraud-check/'

    def setUp(self):
        cache.clear()
        self.dev, self.org = make_developer()

    def check(self, user, **body):
        return api(user).post(self.URL, {'query': 'is badco fine', **body}, format='json')

    def test_blacklist_hit_has_codes_and_the_markets_steps(self):
        FraudBlacklist.objects.create(token='badco')
        r = self.check(admin('super_admin'), market='gb')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['code'], r.data['params'], r.data['recommendation_code']),
                         ('blacklisted', {'token': 'badco'}, 'avoid'))
        self.assertEqual(r.data['verify_step_codes'], ['report_fraud_service', 'report_police'])
        self.assertNotIn('FBR', str(r.data['verify_steps']))
        for market in ('PK', 'AE', 'GB', 'US', 'CA', 'XX', None):
            self.assertEqual('FBR' in str(report_steps(market)), market == 'PK', market)

    def test_market_defaults_to_the_active_organization(self):
        type(self.org).objects.filter(pk=self.org.pk).update(country='AE', market_id='AE')
        FraudBlacklist.objects.create(token='badco')
        self.dev.refresh_from_db()
        r = api(self.dev, self.org).post(self.URL, {'query': 'badco'}, format='json')
        self.assertEqual((r.data['market'], r.data['verify_step_codes'][0]), ('AE', 'report_land_department'))

    def test_ai_answer_in_the_language_and_market(self):
        with patch('apps.verification.services._ai_fraud_check', return_value={'risk': 'low', 'flags': []}) as ai:
            r = self.check(self.dev, market='AE', language='ar')
        self.assertEqual(ai.call_args.kwargs, {'country': 'AE', 'language': 'ar', 'organization': self.org})
        self.assertEqual((r.data['source'], r.data['code'], r.data['language']), ('ai', None, 'ar'))

    def test_unavailable_and_bad_input(self):
        with patch('apps.verification.services._ai_fraud_check', side_effect=RuntimeError):
            got = FraudCheckService.check('x')
        self.assertEqual((got['code'], got['recommendation_code']), ('ai_unavailable', 'try_again'))
        self.assertEqual(self.check(self.dev, market='ZZ').status_code, 400)
        self.assertEqual(self.check(self.dev, language='fr').status_code, 400)

    def test_prompt_takes_the_language(self):
        from apps.ai import llm
        self.assertIn('in English;', llm.render('fraud.check', {'query': 'x'}).text)
        self.assertIn('in Urdu', llm.render('fraud.check', {'query': 'x', 'language': 'Urdu'}).text)

    def test_alerts_are_structured(self):
        p = make_property(org=self.org, owner=self.dev)
        Property.objects.filter(pk=p.pk).update(risk_level='high', ai_score=None)
        DocumentScan.objects.create(status='suspicious', document_type='passport',
                                    red_flags=['stamp_mismatch', 'a', 'b', {'odd': 1}])
        Verification.objects.create(property=p, fraud_flags=['font_change'])
        r = api(admin('super_admin')).get(f'{V1}/verification/fraud/alerts/')
        self.assertEqual(r.status_code, 200)
        rows = {a['type']: a for a in r.data['results']}
        self.assertNotIn('None', rows['property']['detail'])
        self.assertEqual((rows['property']['code'], rows['property']['ai_score']), ('high_risk_listing', None))
        self.assertEqual((rows['verification']['code'], rows['verification']['flags']), ('verification_flags', ['font_change']))
        scan = rows['document_scan']
        self.assertEqual((scan['code'], scan['document_type'], len(scan['flags'])), ('document_flags', 'passport', 4))


# ── FBG-166: why a knowledge file was refused ────────────────────────────────

class KnowledgeFileCodesTest(TestCase):
    def setUp(self):
        cache.clear()
        self.dev, self.org = make_developer()
        self.org.country = 'PK'
        self.org.save()

    def code(self, data, name):
        r = api(self.dev, self.org).post(f'{V1}/ai/knowledge/', {
            'source': 'f', 'title': 'F', 'market': 'PK', 'file': SimpleUploadedFile(name, data)}, format='multipart')
        self.assertEqual(r.status_code, 400, r.data)
        return r.data['error_info']['field_codes']['file'], str(r.data['file'])

    def test_codes(self):
        from tests.test_document_uploads import _pdf
        from tests.test_org_knowledge_api import _text_pdf
        for data, name, want in (
                (b'MZ', 'a.exe', 'unsupported_type'), (b'\xff\xfe\xfa', 'a.txt', 'not_utf8'),
                (b'\x89PNG\r\n\x1a\n0000', 'a.pdf', 'not_a_pdf'), (b'plain text', 'a.pdf', 'not_a_pdf'),
                (_pdf(b'<< /S /JavaScript /JS (x) >>'), 'a.pdf', 'active_content'),
                (_pdf(b'<< /Encrypt 5 0 R >>'), 'a.pdf', 'encrypted'),
                (b'%PDF-1.7\nnot really\n%%EOF\n', 'a.pdf', 'unreadable_pdf')):
            got, text = self.code(data, name)
            self.assertEqual(got, want, text)
            self.assertNotIn('JPEG', text)
        with patch('apps.ai.knowledge_files.MAX_PDF_PAGES', 1):
            self.assertEqual(self.code(_text_pdf('a', 'b'), 'a.pdf')[0], 'too_many_pages')
        with self.settings(KNOWLEDGE_ORG_MAX_CHARS=20):
            self.assertEqual(self.code(_text_pdf('a long line of brochure text'), 'a.pdf')[0], 'too_many_characters')
            self.assertEqual(self.code(b'x' * 100, 'a.txt')[0], 'too_many_characters')

    def test_limits_name_the_numbers(self):
        limits = api(self.dev, self.org).get(f'{V1}/ai/knowledge/').data['limits']
        self.assertEqual((limits['max_pdf_pages'], limits['max_pdf_bytes'] > 0), (300, True))


# ── FBG-167, 168: billing admin ──────────────────────────────────────────────

class BillingAdminTest(TestCase):
    def setUp(self):
        cache.clear()
        self.dev, self.org = make_developer()
        self.c = api(admin('billing_admin'))

    def test_bad_organization_filter_is_400(self):
        for bad in ('abc', '1', "'"):
            r = self.c.get(f'{V1}/billing/admin/invoices/', {'organization': bad})
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn('organization', r.data['error_info']['fields'])
        r = self.c.get(f'{V1}/billing/admin/invoices/', {'organization': str(self.org.pk)})
        self.assertEqual((r.status_code, set(r.data)), (200, {'count', 'limit', 'offset', 'results'}))

    def test_usage_matches_the_organizations_own(self):
        own = api(self.dev, self.org).get(f'{V1}/billing/usage/').data
        url = f'{V1}/billing/admin/organizations/{self.org.pk}/'
        got = self.c.get(url).data
        self.assertEqual((got['usage'], got['limits']), (own['usage'], own['limits']))
        self.assertEqual(set(got['usage']), {'agents', 'inventory', 'wa_tokens'})
        self.assertEqual(got['usage']['agents']['remaining'],
                         max(got['limits']['max_agents'] - got['usage']['agents']['used'], 0))
        self.assertEqual(api(admin('support_admin')).get(url).status_code, 403)

    def test_an_unlimited_plan(self):
        type(self.org).objects.filter(pk=self.org.pk).update(plan='enterprise')
        got = self.c.get(f'{V1}/billing/admin/organizations/{self.org.pk}/').data['usage']['inventory']
        self.assertEqual((got['limit'], got['remaining']), (None, None))

    def test_schema(self):
        from tests.test_openapi_schema import _build_schema
        schema, errors, warnings = _build_schema()
        self.assertEqual((errors, warnings), ({}, {}))
        paths = schema['paths']['/api/v1/billing/admin/invoices/']
        self.assertEqual(paths['get']['operationId'], 'billing_admin_invoices_list')
        self.assertIn('ManualInvoicePage', str(paths['get']['responses']['200']))
        self.assertIn('InvoiceNote', str(schema['paths']['/api/v1/billing/admin/invoices/{id}/']['patch']['requestBody']))
        props = schema['components']['schemas']['OrgBillingState']['properties']
        self.assertLessEqual({'usage', 'limits'}, set(props))
