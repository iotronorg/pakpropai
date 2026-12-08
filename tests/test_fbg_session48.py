"""FBG-086…109 — gaps closed in backend session 48 (owner decisions 2026-12-08). Meta is always mocked."""
import json
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.core.models import AuditLog
from apps.organizations.models import Organization, OrganizationMembership as M
from apps.users.models import OTPCode, User
from tests.factories import (make_agent, make_client, make_developer, make_membership, make_org, make_property,
                             make_user)
from tests.test_runtime import LOCMEM

V1 = '/api/v1'


def api(user=None, org=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def admin(role=None):
    return make_user(role='admin', platform_role=role, is_staff=True)


# ── Sign-up and sign-in (FBG-086, 087, 088, 089, 104) ─────────────────────────

@override_settings(CACHES=LOCMEM)
class OrgSignupTest(TestCase):
    BODY = {'org_name': 'Acme', 'org_type': 'agency', 'country': 'PK', 'admin_name': 'Ali',
            'phone': '+923001234500', 'email': 'ali@example.com', 'password': 'Zq8!long-and-rare'}

    def setUp(self):
        cache.clear()

    def register(self, **kw):
        return api().post(f'{V1}/organizations/register/', {**self.BODY, **kw}, format='json')

    def test_common_password_refused(self):                                     # FBG-087
        r = self.register(password='password123')
        self.assertEqual(r.status_code, 400)
        self.assertIn('password', r.data)
        self.assertFalse(User.objects.filter(phone=self.BODY['phone']).exists())

    @patch('apps.notifications.delivery.enqueue_otp')
    def test_resend_code_only_while_waiting(self, _send):                       # FBG-086
        self.assertEqual(self.register().status_code, 201)
        codes = lambda: OTPCode.objects.filter(phone=self.BODY['phone'], purpose='org_registration').count()
        first = codes()
        r = api().post(f'{V1}/auth/otp/send/', {'phone': self.BODY['phone'], 'purpose': 'org_registration'},
                       format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(codes(), first + 1)
        # Verified, or a number that never signed up: same answer, no code.
        User.objects.filter(phone=self.BODY['phone']).update(is_phone_verified=True)
        cache.clear()
        for phone in (self.BODY['phone'], '+923001234599'):
            r = api().post(f'{V1}/auth/otp/send/', {'phone': phone, 'purpose': 'org_registration'}, format='json')
            self.assertEqual(r.status_code, 200)
        self.assertEqual(codes(), first + 1)
        self.assertEqual(OTPCode.objects.filter(phone='+923001234599').count(), 0)


@override_settings(CACHES=LOCMEM)
class SignInLimitTest(TestCase):
    def setUp(self):
        cache.clear()

    def login(self, ident, ip='10.1.1.1'):
        return api().post(f'{V1}/auth/login/', {'identifier': ident, 'password': 'wrong'}, format='json',
                          REMOTE_ADDR=ip)

    def test_limit_per_account_not_per_office(self):                             # FBG-089, FBG-088
        from apps.core.throttles import LoginAccountThrottle, LoginIPThrottle
        with patch.object(LoginAccountThrottle, 'THROTTLE_RATES', {'login_account': '2/hour'}), \
                patch.object(LoginIPThrottle, 'THROTTLE_RATES', {'login_ip': '100/hour'}):
            for i in range(6):                                                  # six colleagues, one office
                self.assertEqual(self.login(f'+92300100000{i}').status_code, 401)
            self.assertEqual(self.login('+923001000000').status_code, 401)
            r = self.login('+923001000000')
        self.assertEqual(r.status_code, 429)
        self.assertGreaterEqual(r.data['retry_after'], 1)
        self.assertTrue(r.has_header('Retry-After'))

    def test_retry_after_is_readable_cross_origin(self):                         # FBG-088
        from django.conf import settings
        self.assertIn('Retry-After', settings.CORS_EXPOSE_HEADERS)


class InactiveCodeTest(TestCase):
    def test_codes_for_a_deactivated_account(self):                              # FBG-104
        user = make_client()
        access, refresh = str(AccessToken.for_user(user)), str(RefreshToken.for_user(user))
        User.objects.filter(pk=user.pk).update(is_active=False)
        c = APIClient()
        r = c.get(f'{V1}/auth/me/', HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (401, 'user_inactive'))
        c.cookies['refresh_token'] = refresh
        r = c.post(f'{V1}/auth/token/refresh/')
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()['error_info']['code'], 'user_inactive')


# ── Plan usage from the database (FBG-090) ────────────────────────────────────

class UsageTest(TestCase):
    def test_counts_seats_and_counted_listings(self):
        owner, org = make_developer(org=make_org(name='Prime'))
        make_agent(org=org, is_active=True)
        joined = make_user(role='agent')
        make_membership(joined, org, role='agent')                              # joined by invite
        left = make_user(role='agent')
        make_membership(left, org, role='agent', is_active=False)
        viewer = make_user()
        make_membership(viewer, org, role='viewer')
        for st in ('published', 'under_offer', 'pending_review', 'draft', 'archived', 'sold', 'expired'):
            make_property(org=org, status=st)
        make_property(org=make_org(name='Other'), status='published')
        r = api(owner, org).get(f'{V1}/billing/usage/')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['usage']['agents']['used'], r.data['usage']['inventory']['used']), (2, 3))
        from apps.billing.ledger import UsageLedger
        self.assertFalse(UsageLedger.within_limit(str(org.pk), 'trial', 'agents'))     # trial: 2 seats


# ── Live updates in any organization (FBG-092) ────────────────────────────────

class SecondOrgSocketTest(TransactionTestCase):
    def test_member_of_a_second_org_connects_and_others_are_closed_4003(self):
        owner, org_a = make_developer(org=make_org(name='A'))
        org_b = make_org(name='B')
        make_membership(owner, org_b, role='org_admin')
        stranger = make_org(name='C')

        async def run():
            from config.asgi import application
            token = str(AccessToken.for_user(owner))
            comm = WebsocketCommunicator(application, f'/ws/agent/org/{org_b.id}/?token={token}')
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            self.assertEqual((await comm.receive_json_from(timeout=2))['type'], 'connected')
            await comm.disconnect()
            comm = WebsocketCommunicator(application, f'/ws/agent/org/{stranger.id}/?token={token}')
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            out = await comm.receive_output(timeout=2)
            self.assertEqual((out['type'], out.get('code')), ('websocket.close', 4003))
        async_to_sync(run)()


# ── Schema (FBG-093, 094, 097, 102, 105, 109) ─────────────────────────────────

class SchemaTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from drf_spectacular.generators import SchemaGenerator
        cls.schema = SchemaGenerator().get_schema(request=None, public=True)

    def op(self, path, method):
        return self.schema['paths'][f'/api/v1/{path}'][method]

    def test_shapes(self):
        params = [p['name'] for p in self.op('me/preferences/{id}/', 'delete').get('parameters', [])]
        self.assertNotIn('pk', params)                                                       # 093
        ok = lambda path, method, code='200': self.op(path, method)['responses'][code].get('content')
        for path, method in (('inbox/whatsapp/{id}/', 'get'), ('inbox/', 'get'),             # 094
                             ('moderation/duplicates/', 'get'), ('moderation/duplicates/{id}/', 'get'),
                             ('moderation/duplicates/{id}/action/', 'post'),                   # 097
                             ('threads/{id}/block/', 'delete'),                                # 102
                             ('verification/queue/{id}/', 'get'),                              # 109
                             ('properties/{id}/rescore/', 'post')):
            self.assertTrue(ok(path, method), (path, method))
        self.assertIn('page', [p['name'] for p in self.op('moderation/duplicates/', 'get')['parameters']])
        self.assertIn('multipart/form-data', self.op('threads/{id}/messages/', 'post')['requestBody']['content'])
        self.assertIn('status', [p['name'] for p in self.op('agents/', 'get')['parameters']])  # 105


# ── Moderation (FBG-095, 096) ─────────────────────────────────────────────────

class ModerationTest(TestCase):
    def test_market_moderator_sees_facts_and_photos(self):                      # FBG-095
        from apps.moderation import services as MS
        from apps.moderation.models import MarketModerator
        _, org = make_developer(org=make_org(name='Prime'))
        p = make_property(org=org, status='pending_review', bedrooms=3, purpose='sale')
        item = MS.open_item(p, 'new')
        mod = make_user()
        MarketModerator.objects.create(user=mod, market_id=p.market_id)
        r = api(mod).get(f'{V1}/moderation/items/{item.pk}/')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['facts']['city'], r.data['facts']['bedrooms'], r.data['facts']['purpose']),
                         ('Lahore', 3, 'sale'))
        self.assertEqual(r.data['photos'], [])

    def test_digest_is_not_masked(self):                                        # FBG-096
        from apps.compliance.middleware import PIIMaskingMiddleware
        from unittest.mock import MagicMock
        digest = 'ffbacc20773494758d3' + '0' * 45
        req = RequestFactory().post(f'/api/v1/moderation/items/{"a" * 8}-aaaa-aaaa-aaaa-{"a" * 12}/decision/',
                                    data=json.dumps({'seen': digest, 'note': '+923001234567'}).encode(),
                                    content_type='application/json')
        PIIMaskingMiddleware(get_response=lambda r: MagicMock(status_code=200))(req)
        body = json.loads(req.body)
        self.assertEqual(body['seen'], digest)
        self.assertNotIn('+923001234567', body['note'])


# ── Public pages (FBG-098, 099, 100, 101, 103) ────────────────────────────────

@override_settings(CACHES=LOCMEM)
class PublicListingTest(TestCase):
    def setUp(self):
        cache.clear()
        _, self.org = make_developer(org=make_org(name='Prime'))
        self.p = make_property(org=self.org, status='published')
        from apps.properties.models import Property
        Property.objects.filter(pk=self.p.pk).update(is_sandbox=False)

    def detail(self):
        cache.clear()
        return api().get(f'{V1}/public/listings/{self.p.pk}/')

    def test_contact_org_number_then_platform(self):                            # FBG-098
        with self.settings(WHATSAPP_PUBLIC_NUMBER=''):
            self.assertIsNone(self.detail().json()['contact'])
        with self.settings(WHATSAPP_PUBLIC_NUMBER='+923000000001'):
            c = self.detail().json()['contact']
            self.assertEqual(c['channel'], 'platform')
            self.assertTrue(c['whatsapp_url'].startswith('https://wa.me/923000000001?text='))
            from apps.whatsapp.models import OrgWhatsAppConfig
            OrgWhatsAppConfig.objects.create(organization=self.org, phone_number_id='111', display_phone='+971500000002',
                                             is_active=True)
            self.assertEqual(self.detail().json()['contact']['channel'], 'platform')     # not confirmed yet
            Organization.objects.filter(pk=self.org.pk).update(wa_phone_number_id='111')
            c = self.detail().json()['contact']
            self.assertEqual(c['channel'], 'organization')
            self.assertIn('971500000002', c['whatsapp_url'])
            self.assertIn(self.p.ref_no, c['prefilled_text'])

    def test_attribute_labels(self):                                             # FBG-099
        from apps.properties.models import Property
        schema = {'fields': {'possession': {'type': 'enum', 'values': ['available', 'not_available'],
                                            'label': 'Possession'}, 'corner': {'type': 'boolean'}}}
        Property.objects.filter(pk=self.p.pk).update(attributes={'possession': 'not_available', 'corner': True})
        with patch.object(Property, 'attribute_schema_for', return_value=schema):
            labels = self.detail().json()['attribute_labels']
        self.assertEqual(labels['possession']['label'], 'Possession')
        self.assertEqual(labels['possession']['choices']['not_available'], 'Not available')
        self.assertEqual(labels['corner'], {'label': 'Corner', 'type': 'boolean'})

    def test_comparison_names_amenities(self):                                   # FBG-103
        from apps.properties import comparison
        from apps.properties.models import Amenity
        pool = Amenity.objects.create(key='pool_x', labels={'en': 'Pool', 'ar': 'مسبح'}, is_active=True)
        other = make_property(org=self.org, status='published')
        self.p.amenities.add(pool)
        out = comparison.compare(comparison.load([self.p.pk, other.pk]))
        self.assertEqual(out['amenity_labels']['pool_x']['ar'], 'مسبح')


class SavedSearchAndFeedbackTest(TestCase):
    def test_summary_and_place_names(self):                                      # FBG-100
        from apps.locations.models import Location
        from apps.preferences.models import SavedSearch
        user = make_client()
        loc = Location.objects.filter(is_active=True).first() or Location.objects.create(name='Gulberg')
        from django.utils import timezone
        now = timezone.now()
        SavedSearch.objects.create(user=user, name='mine', consented_at=now, since=now, next_run_at=now, criteria={
            'market': 'PK', 'purpose': 'sale', 'category': 'residential', 'location': {'location_ids': [loc.pk]},
            'bedrooms': {'min': 3}})
        row = api(user).get(f'{V1}/me/saved-searches/').data['results'][0]
        self.assertEqual(row['places'], [{'id': loc.pk, 'name': loc.name}])
        self.assertIn('3+ bed', row['summary'])
        self.assertIn(loc.name, row['summary'])


# ── Templates per organization (FBG-091) are in test_fbg_whatsapp.py ──────────


# ── Platform admin roles (FBG-106, 107, 108, 109) ─────────────────────────────

class UserAdminTest(TestCase):
    def setUp(self):
        self.person = make_client(cnic='35202-1234567-1')

    def test_list_is_paged_and_has_no_national_id(self):                        # FBG-106
        r = api(admin('support_admin')).get(f'{V1}/auth/users/?is_active=true&page_size=1')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data['results']), 1)
        self.assertIn('next', r.data)
        self.assertNotIn('cnic', r.data['results'][0])
        self.assertNotIn('35202', json.dumps(api(admin('support_admin')).get(f'{V1}/auth/users/').data))

    def test_writes_for_super_and_ops_only(self):                                # FBG-107
        url = f'{V1}/auth/users/{self.person.pk}/'
        for role in ('support_admin', 'compliance_admin', 'billing_admin'):
            self.assertEqual(api(admin(role)).patch(url, {'name': 'X'}, format='json').status_code, 403, role)
            self.assertEqual(api(admin(role)).post(f'{V1}/auth/users/', {'phone': '+923009990001'},
                                                   format='json').status_code, 403, role)
        ops = admin('ops_admin')
        self.assertEqual(api(ops).patch(url, {'name': 'Renamed'}, format='json').status_code, 200)
        r = api(ops).patch(url, {'is_active': False}, format='json')
        self.assertEqual(r.data['error_info']['code'], 'users.use_activation_action')
        r = api(ops).patch(url, {'role': 'admin'}, format='json')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (403, 'users.admin_role_super_only'))
        r = api(ops).patch(url, {'role': 'agent'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(AuditLog.objects.filter(target_id=str(self.person.pk), detail__contains='client → agent'))
        r = api(admin('super_admin')).delete(url)
        self.assertEqual((r.status_code, r.data['error_info']['code']), (405, 'users.hard_delete_removed'))

    def test_reactivate_needs_reason_and_is_audited(self):                       # FBG-107
        ops = admin('ops_admin')
        api(ops).post(f'{V1}/auth/users/{self.person.pk}/deactivate/', {'reason': 'fraud check'}, format='json')
        url = f'{V1}/auth/users/{self.person.pk}/reactivate/'
        self.assertEqual(api(ops).post(url, {}, format='json').status_code, 400)
        self.assertEqual(api(admin('support_admin')).post(url, {'reason': 'x'}, format='json').status_code, 403)
        r = api(ops).post(url, {'reason': 'cleared'}, format='json')
        self.assertEqual((r.status_code, r.data['is_active']), (200, True))
        self.assertTrue(AuditLog.objects.filter(detail='Account reactivated: cleared').exists())


class OrgAndAgentAdminTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer(org=make_org(name='Prime'))

    def test_org_writes_and_audit(self):                                          # FBG-108
        url = f'{V1}/organizations/{self.org.pk}/'
        self.assertEqual(api(admin('billing_admin')).get(url).status_code, 200)
        self.assertEqual(api(admin('ai_admin')).get(url).status_code, 403)
        self.assertEqual(api(admin('billing_admin')).patch(url, {'is_verified': False}, format='json').status_code, 403)
        ops = admin('ops_admin')
        Organization.objects.filter(pk=self.org.pk).update(is_verified=True)
        self.assertEqual(api(ops).patch(url, {'is_verified': False}, format='json').status_code, 200)
        self.assertTrue(AuditLog.objects.filter(target_id=str(self.org.pk), detail__contains='is_verified').exists())
        self.assertEqual(api(ops).post(f'{url}suspend/', {}, format='json').status_code, 400)       # reason
        self.assertEqual(api(admin('support_admin')).post(f'{url}suspend/', {'reason': 'x'},
                                                          format='json').status_code, 403)
        self.assertEqual(api(ops).post(f'{url}suspend/', {'reason': 'unpaid'}, format='json').status_code, 200)
        self.assertTrue(AuditLog.objects.filter(detail='Organization suspended: unpaid').exists())

    def test_members_for_admins(self):                                           # FBG-108
        url = f'{V1}/organizations/{self.org.pk}/members/'
        r = api(admin('support_admin')).get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['results'][0]['role'], 'owner')
        self.assertIsNone(r.data['results'][0]['user_phone'])
        self.assertEqual(api(admin('ops_admin')).get(url).data['results'][0]['user_phone'], self.owner.phone)
        self.assertEqual(api(self.owner, self.org).get(url).status_code, 403)
        self.assertEqual(api(admin('ai_admin')).get(url).status_code, 403)

    def test_agent_approval_roles_and_audit(self):                                # FBG-108
        from apps.agents.models import Agent
        _, agent = make_agent(org=self.org)
        Agent.objects.filter(pk=agent.pk).update(registration_status='pending')
        url = f'{V1}/agents/{agent.pk}/approve/'
        self.assertEqual(api(admin('support_admin')).post(url).status_code, 403)
        self.assertEqual(api(admin('support_admin')).get(f'{V1}/agents/?status=pending').status_code, 200)
        self.assertEqual(api(admin('billing_admin')).get(f'{V1}/agents/').status_code, 403)
        with patch('apps.billing.ledger.UsageLedger.within_limit', return_value=True):
            self.assertEqual(api(admin('ops_admin')).post(url).status_code, 200)
        self.assertTrue(AuditLog.objects.filter(target_id=str(agent.pk), action='approve').exists())

    @patch('apps.agents.services.CompaniesHouseVerifier.verify',
           return_value={'status': 'active', 'is_active': True, 'company_name': 'ACME LTD'})
    def test_companies_house_for_a_given_agent(self, _verify):                    # FBG-108
        gb = make_org(name='UK Homes', country='GB')
        _, agent = make_agent(org=gb)
        r = api(admin('ops_admin')).post(f'{V1}/agents/verify-companies-house/',
                                         {'companies_house_number': '01234567', 'agent_id': agent.pk}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        agent.refresh_from_db()
        self.assertEqual(agent.companies_house_number, '01234567')
        r = api(self.owner, self.org).post(f'{V1}/agents/verify-companies-house/',
                                           {'companies_house_number': '01234567', 'agent_id': agent.pk}, format='json')
        self.assertEqual(r.status_code, 403)


class ListingAndVerificationAdminTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.p = make_property(org=self.org, status='published')

    def test_listing_moves_for_super_and_ops_only(self):                         # FBG-109
        url = f'{V1}/properties/{self.p.pk}/transitions/'
        for role in ('billing_admin', 'compliance_admin', 'support_admin'):
            r = api(admin(role)).post(url, {'to': 'suspended', 'reason': 'x'}, format='json')
            self.assertIn(r.status_code, (403, 404), role)
            self.assertEqual(api(admin(role)).post(f'{V1}/properties/{self.p.pk}/rescore/').status_code, 403, role)
        r = api(admin('ops_admin')).post(url, {'to': 'suspended', 'reason': 'spam'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)

    def test_verification_desk_paging_detail_and_audit(self):                    # FBG-109
        from apps.verification.models import Verification
        vs = [Verification.objects.create(property=self.p, requested_by=self.owner) for _ in range(3)]
        r = api(admin('billing_admin')).get(f'{V1}/verification/queue/')
        self.assertEqual(r.status_code, 403)
        cmp = admin('compliance_admin')
        r = api(cmp).get(f'{V1}/verification/queue/?page_size=2')
        self.assertEqual((r.status_code, r.data['count'], len(r.data['results'])), (200, 3, 2))
        self.assertEqual(api(cmp).get(f'{V1}/verification/queue/{vs[0].pk}/').data['id'], str(vs[0].pk))
        self.assertEqual(api(self.owner, self.org).get(f'{V1}/verification/queue/{vs[0].pk}/').status_code, 200)
        self.assertEqual(api(admin('billing_admin')).patch(f'{V1}/verification/queue/{vs[0].pk}/',
                                                           {'status': 'passed'}, format='json').status_code, 403)
        with patch('apps.verification.views.notify_verification_status_change'), \
                patch('apps.verification.tasks.generate_certificate_task'):
            r = api(cmp).patch(f'{V1}/verification/queue/{vs[0].pk}/', {'status': 'passed'}, format='json')
            self.assertEqual(r.status_code, 200, r.data)
            r = api(cmp).post(f'{V1}/verification/bulk-reject/', {'verification_ids': [str(vs[1].pk)],
                                                                  'notes': 'blurred'}, format='json')
            self.assertEqual(r.data['rejected'], 1)
        self.assertEqual(AuditLog.objects.filter(target_model__icontains='verification').count(), 2)
