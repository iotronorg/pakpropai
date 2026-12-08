"""FBG-110…124 — gaps closed in backend session 49 (owner decisions 2026-12-08)."""
import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.compliance.models import (ComplianceSanctionRecord, DataDeletionRequest, PrivacyAuditLog,
                                    SanctionScreeningResult)
from apps.config.models import SystemConfig
from apps.core.models import AuditEvent, AuditLog
from apps.verification.models import FraudBlacklist
from apps.verification.services import FraudCheckService
from tests.factories import make_developer, make_lead, make_user
from tests.test_runtime import LOCMEM

V1 = '/api/v1'


def api(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


def admin(role=None):
    return make_user(role='admin', platform_role=role, is_staff=True)


# ── FBG-110: fraud blacklist ──────────────────────────────────────────────────

@override_settings(CACHES=LOCMEM)
class BlacklistTest(TestCase):
    URL = f'{V1}/verification/fraud/blacklist/'

    def setUp(self):
        cache.clear()
        self.admin = admin('super_admin')

    def test_reason_required(self):
        r = api(self.admin).post(self.URL, {'token': '+923001112223'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (400, 'blacklist.reason_required'))
        self.assertFalse(FraudBlacklist.objects.exists())

    def test_add_update_remove_audited_without_token(self):
        c = api(self.admin)
        r = c.post(self.URL, {'token': '+923001112223', 'reason': 'scam report'}, format='json')
        self.assertEqual(r.status_code, 201)
        other = admin('ops_admin')
        r2 = api(other).post(self.URL, {'token': '+923001112223', 'reason': 'second report', 'ttl_days': 30},
                             format='json')
        self.assertEqual(r2.status_code, 200)
        entry = FraudBlacklist.objects.get()
        self.assertEqual(entry.added_by, self.admin)                       # first lister kept
        self.assertEqual(entry.reason, 'second report')
        self.assertEqual(api(self.admin).delete(f'{self.URL}{entry.pk}/').status_code, 204)
        logs = list(AuditLog.objects.filter(target_model='FraudBlacklist').order_by('created_at'))
        self.assertEqual([l.detail for l in logs],
                         ['fraud_blacklist.added', 'fraud_blacklist.updated', 'fraud_blacklist.removed'])
        self.assertEqual(logs[1].actor, other)
        self.assertEqual(logs[1].before['reason'], 'scam report')
        self.assertEqual(logs[1].after['reason'], 'second report')
        self.assertNotIn('+923001112223', json.dumps([l.before or {} for l in logs] + [l.after or {} for l in logs]))
        self.assertTrue(AuditEvent.objects.filter(action='fraud_blacklist.removed').exists())

    def test_phrase_matches(self):
        r = api(self.admin).post(self.URL, {'token': '  Green   Valley ', 'reason': 'fake society'}, format='json')
        self.assertEqual((r.status_code, r.data['token']), (201, 'green valley'))
        self.assertEqual(FraudCheckService.check('Is GREEN valley phase 2 legit?')['source'], 'blacklist')
        with patch('apps.verification.services._ai_fraud_check', return_value={'risk': 'low'}):
            self.assertEqual(FraudCheckService.check('green fields and a valley')['source'], 'ai')

    def test_too_many_words(self):
        r = api(self.admin).post(self.URL, {'token': 'a b c d e f g', 'reason': 'x'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (400, 'blacklist.too_many_words'))


# ── FBG-113, 114, 117: screenings and sanctions ───────────────────────────────

class ScreeningReviewTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.sr = SanctionScreeningResult.objects.create(screened_name='A Person', org=self.org, status='flagged')

    def url(self, sr=None):
        return f'{V1}/compliance/screenings/{(sr or self.sr).pk}/review/'

    def test_compliance_admin_reviews_with_note(self):
        reviewer = admin('compliance_admin')
        r = api(reviewer).post(self.url(), {'outcome': 'clear', 'note': 'Different date of birth'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['status'], r.data['review_note'], r.data['reviewed_by_id']),
                         ('clear', 'Different date of birth', str(reviewer.pk)))
        log = AuditLog.objects.get(detail='screening.reviewed')
        self.assertEqual((log.before['status'], log.after['status']), ('flagged', 'clear'))
        # A mistake is corrected by reviewing again.
        r = api(reviewer).post(self.url(), {'outcome': 'blocked', 'note': 'Confirmed'}, format='json')
        self.assertEqual(r.data['status'], 'blocked')
        self.assertEqual(api(self.dev).get(f'{V1}/compliance/screenings/{self.sr.pk}/').data['review_note'],
                         'Confirmed')

    def test_who_may_review(self):
        body = {'outcome': 'clear', 'note': 'x'}
        for user in (self.dev, admin('ops_admin'), admin('support_admin')):
            self.assertEqual(api(user).post(self.url(), body, format='json').status_code, 403, user)
        self.assertEqual(api(admin('super_admin')).post(self.url(), body, format='json').status_code, 200)

    def test_refusals(self):
        c = api(admin('compliance_admin'))
        self.assertEqual(c.post(self.url(), {'outcome': 'clear'}, format='json').status_code, 400)
        self.assertEqual(c.post(self.url(), {'outcome': 'flagged', 'note': 'x'}, format='json').status_code, 400)
        clear = SanctionScreeningResult.objects.create(screened_name='B', org=self.org, status='clear')
        r = c.post(self.url(clear), {'outcome': 'blocked', 'note': 'x'}, format='json')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (409, 'screening.not_flagged'))
        self.sr.refresh_from_db()
        self.assertEqual(self.sr.status, 'flagged')

    def test_exports_use_list_filters(self):                                    # FBG-114
        SanctionScreeningResult.objects.create(screened_name='Clear One', org=self.org, status='clear')
        c = api(self.dev)
        body = c.get(f'{V1}/compliance/screenings/export/', {'status': 'flagged'}).content.decode()
        self.assertIn('A Person', body)
        self.assertNotIn('Clear One', body)
        self.assertEqual(c.get(f'{V1}/compliance/screenings/', {'date_from': 'nope'}).status_code, 400)
        PrivacyAuditLog.objects.create(org=self.org, action='consent_change', jurisdiction='PK')
        PrivacyAuditLog.objects.create(org=self.org, action='export_generated', jurisdiction='PK')
        body = c.get(f'{V1}/compliance/privacy-audit/export/', {'action': 'consent_change'}).content.decode()
        self.assertIn('consent_change', body)
        self.assertNotIn('export_generated', body)

    def test_sanction_changes_audited(self):                                    # FBG-117
        c = api(admin('compliance_admin'))
        r = c.post(f'{V1}/compliance/sanctions/', {'name': 'Bad Actor', 'id_number': '1234567890123'},
                   format='json')
        rec_id = r.data['id']
        c.patch(f'{V1}/compliance/sanctions/{rec_id}/', {'risk_level': 'medium'}, format='json')
        c.delete(f'{V1}/compliance/sanctions/{rec_id}/')
        logs = list(AuditLog.objects.filter(target_model='ComplianceSanctionRecord').order_by('created_at'))
        self.assertEqual([l.detail for l in logs], ['sanction.added', 'sanction.updated', 'sanction.deactivated'])
        self.assertEqual((logs[1].before['risk_level'], logs[1].after['risk_level']), ('high', 'medium'))
        self.assertFalse(logs[2].after['is_active'])
        self.assertNotIn('1234567890123', json.dumps([l.after for l in logs]))
        self.assertFalse(ComplianceSanctionRecord.objects.get(pk=rec_id).is_active)


# ── FBG-115, 116: erasure requests ────────────────────────────────────────────

class ErasureTest(TestCase):
    def ask(self, user, phone):
        with patch('apps.compliance.tasks.execute_rtbf_erasure.delay'):
            return api(user).post(f'{V1}/compliance/rtbf/initiate/', {'phone_e164': phone}, format='json')

    def test_refusal_codes(self):                                               # FBG-115
        boss = admin('super_admin')
        self.assertEqual(self.ask(boss, 'nope').data['code'], 'rtbf.invalid_phone')
        self.assertEqual(self.ask(boss, '+923009999999').data['code'], 'rtbf.unknown_customer')
        self.assertEqual(self.ask(boss, admin().phone).data['code'], 'account.staff')
        dev, _ = make_developer()
        r = self.ask(boss, dev.phone)
        self.assertEqual((r.status_code, r.data['code'], r.data['error_info']['code']),
                         (400, 'account.owns_organization', 'account.owns_organization'))

    def test_list(self):                                                        # FBG-116
        dev, org = make_developer()
        other_dev, other_org = make_developer(org_name='Other')
        mine, theirs = make_user(role='client'), make_user(role='client')
        make_lead(mine, org=org)
        make_lead(theirs, org=other_org)
        self.assertEqual(self.ask(dev, mine.phone).status_code, 202)
        self.assertEqual(self.ask(other_dev, theirs.phone).status_code, 202)
        r = api(dev).get(f'{V1}/compliance/rtbf/')
        self.assertEqual((r.status_code, r.data['count']), (200, 1))
        row = r.data['results'][0]
        self.assertEqual(set(row), {'id', 'status', 'regulation', 'request_source', 'requested_at', 'completed_at',
                                    'erasure_scope'})
        self.assertNotIn(mine.phone, json.dumps(r.data, default=str))
        boss = api(admin('compliance_admin'))
        self.assertEqual(boss.get(f'{V1}/compliance/rtbf/').data['count'], 2)
        self.assertEqual(boss.get(f'{V1}/compliance/rtbf/', {'org': str(org.pk)}).data['count'], 1)
        self.assertEqual(boss.get(f'{V1}/compliance/rtbf/', {'status': 'completed'}).data['count'], 0)
        self.assertEqual(boss.get(f'{V1}/compliance/rtbf/', {'status': 'bogus'}).status_code, 400)
        DataDeletionRequest.objects.update(status='completed')
        self.assertEqual(boss.get(f'{V1}/compliance/rtbf/', {'status': 'completed'}).data['count'], 2)
        self.assertEqual(api(make_user(role='agent')).get(f'{V1}/compliance/rtbf/').status_code, 403)


# ── FBG-119, 120, 124: platform configuration ─────────────────────────────────

@override_settings(CACHES=LOCMEM)
class ConfigTest(TestCase):
    URL = f'{V1}/config/'

    def setUp(self):
        cache.clear()

    def test_only_super_and_ops(self):                                          # FBG-119
        for role in ('billing_admin', 'support_admin', 'ai_admin', 'compliance_admin'):
            u = admin(role)
            self.assertEqual(api(u).get(self.URL).status_code, 403, role)
            self.assertEqual(api(u).patch(self.URL, {'bank_account_name': 'x'}, format='json').status_code, 403)
        self.assertEqual(api(admin('ops_admin')).get(self.URL).status_code, 200)
        self.assertEqual(api(admin('super_admin')).get(self.URL).status_code, 200)

    def test_frozen_flags(self):                                                # FBG-119
        c = api(admin('super_admin'))
        r = c.patch(self.URL, {'feature_voice_calls': 'true', 'bank_account_name': 'Acme'}, format='json')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (400, 'config.frozen_flag'))
        self.assertFalse(SystemConfig.objects.exists())                         # nothing saved
        self.assertEqual(c.patch(self.URL, {'feature_voice_calls': 'false'}, format='json').status_code, 200)
        with self.settings(CONFIG_UNFROZEN_FLAGS=['feature_voice_calls']):
            r = c.patch(self.URL, {'feature_voice_calls': 'true'}, format='json')
            self.assertEqual((r.status_code, r.data['feature_voice_calls']), (200, 'true'))
        self.assertEqual(c.patch(self.URL, {'feature_deal_lock': 'true'}, format='json').status_code, 400)

    def test_changes_audited_by_key(self):                                      # FBG-120
        c = api(admin('ops_admin'))
        c.patch(self.URL, {'stripe_secret_key': 'sk_live_secret', 'bank_account_name': 'Acme',
                           'gemini_api_key': '__configured__'}, format='json')
        log = AuditLog.objects.get(detail='config.updated')
        self.assertEqual(log.after, {'keys': ['bank_account_name', 'stripe_secret_key']})
        self.assertNotIn('sk_live_secret', json.dumps([log.before, log.after, log.detail]))
        c.patch(self.URL, {'bank_account_name': 'Acme'}, format='json')          # unchanged: no event
        self.assertEqual(AuditLog.objects.filter(detail='config.updated').count(), 1)

    @override_settings(GEMINI_MODEL='gemini-from-env', BASE_URL='https://api.example.com', AI_BACKEND='local',
                       OPENAI_API_KEY='sk-env')
    def test_effective_values(self):                                            # FBG-124
        c = api(admin('super_admin'))
        SystemConfig.objects.create(key='gemini_model', value='ignored-db-value')
        d = c.get(self.URL).data
        self.assertEqual((d['gemini_model'], d['sources']['gemini_model']), ('gemini-from-env', 'env'))
        self.assertEqual((d['base_url'], d['sources']['base_url']), ('https://api.example.com', 'env'))
        self.assertEqual((d['ai_backend'], d['sources']['ai_backend']), ('local', 'env'))
        self.assertEqual((d['openai_api_key'], d['sources']['openai_api_key']), ('__configured__', 'env'))
        self.assertEqual(d['sources']['jazzcash_number'], 'default')
        self.assertIn('ai_backend', d['read_only'])
        d = c.patch(self.URL, {'base_url': 'https://db.example.com', 'ai_backend': 'gemini'}, format='json').data
        self.assertEqual((d['base_url'], d['sources']['base_url']), ('https://db.example.com', 'db'))
        self.assertFalse(SystemConfig.objects.filter(key='ai_backend').exists())


# ── FBG-120, 122, 123: circuits, outages, security chain ──────────────────────

@override_settings(CACHES=LOCMEM)
class OpsTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_circuit_reset_audited(self):                                       # FBG-120
        from apps.resilience.resilience_engine import _REGISTRY
        service = next(iter(_REGISTRY))
        r = api(admin('ops_admin')).post(f'{V1}/sla/circuits/{service}/reset/')
        self.assertEqual(r.status_code, 200)
        log = AuditLog.objects.get(detail='circuit.reset')
        self.assertEqual(log.after['service'], service)

    def test_outage_time_is_iso(self):                                          # FBG-122
        from datetime import datetime

        from apps.resilience.resilience_engine import OutageFlagService
        with patch('apps.resilience.resilience_engine._cache', return_value=cache):
            OutageFlagService.set_outage('meta_cloud_api', True, 0.5)
            value = OutageFlagService.get_all_outages()['meta_cloud_api']['updated_at']
        self.assertIsNotNone(datetime.fromisoformat(value).tzinfo)

    def test_security_chain_checks_newest_and_counts(self):                     # FBG-123
        from apps.security.models import ApiSecurityEvent
        for i in range(5):
            ApiSecurityEvent.objects.create(event_type=ApiSecurityEvent.EventType.choices[0][0],
                                            severity=ApiSecurityEvent._meta.get_field('severity').choices[0][0],
                                            endpoint=f'/e{i}/')
        c = api(admin('super_admin'))
        r = c.get(f'{V1}/security/chain-verify/', {'limit': 3})
        self.assertEqual((r.data['valid'], r.data['records_checked']), (True, 3))
        r = c.get(f'{V1}/security/chain-verify/', {'limit': 1000})
        self.assertEqual((r.data['valid'], r.data['records_checked']), (True, 5))
        newest = ApiSecurityEvent.objects.order_by('-created_at').first()
        ApiSecurityEvent.objects.filter(pk=newest.pk).update(endpoint='/tampered/')
        self.assertFalse(c.get(f'{V1}/security/chain-verify/', {'limit': 2}).data['valid'])
        self.assertEqual(c.get(f'{V1}/security/events/', {'ip': 'not-an-ip'}).status_code, 400)


# ── FBG-111, 112, 118, 121: schema ────────────────────────────────────────────

class SchemaTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from drf_spectacular.generators import SchemaGenerator
        cls.schema = SchemaGenerator().get_schema(request=None, public=True)

    def ok(self, path, method='get'):
        return self.schema['paths'][path][method]['responses']['200']['content']['application/json']['schema']

    def component(self, ref):
        return self.schema['components']['schemas'][ref['$ref'].rsplit('/', 1)[1]]

    def test_typed_answers(self):
        for path in ('/api/v1/ai/ops/overview/', '/api/v1/ai/ops/traces/', '/api/v1/ai/ops/traces/{id}/',
                     '/api/v1/ai/ops/prompts/', '/api/v1/ai/ops/prompts/{name}/', '/api/v1/ai/ops/models/',
                     '/api/v1/ai/ops/model-prices/', '/api/v1/ai/ops/tools/', '/api/v1/ai/ops/evals/',
                     '/api/v1/ai/ops/evals/{id}/', '/api/v1/markets/', '/api/v1/markets/{code}/',
                     '/api/v1/audit-events/', '/api/v1/audit-events/verify/',
                     '/api/v1/compliance/screenings/{screening_id}/', '/api/v1/compliance/rtbf/'):
            self.assertTrue(self.component(self.ok(path)).get('properties'), path)

    def test_overview_has_every_breakdown(self):                                # FBG-125
        props = self.component(self.ok('/api/v1/ai/ops/overview/'))['properties']
        for key in ('by_route', 'by_model', 'by_prompt', 'grounding', 'errors'):
            self.assertEqual(props[key]['additionalProperties']['type'], 'integer', key)

    def test_inbox_agent_id_is_integer(self):                                   # FBG-111
        row = self.schema['components']['schemas']['InboxRow']['properties']['assigned_agent']
        ref = next(x for x in row['oneOf'] if '$ref' in x)
        self.assertEqual(self.component(ref)['properties']['id']['type'], 'integer')

    def test_security_event_filters(self):                                      # FBG-121
        names = {p['name'] for p in self.schema['paths']['/api/v1/security/events/']['get']['parameters']}
        self.assertLessEqual({'event_type', 'ip', 'org_id'}, names)
