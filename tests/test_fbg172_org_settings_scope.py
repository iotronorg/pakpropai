"""FBG-172: payment settings and API keys for the workspace settings screens (SCR-ORG-106, SCR-ORG-107).

Both used to require the legacy account role ``developer``. Now: owners and org admins of the
organization the request names (membership), or a legacy developer's own organization — the rule
billing (FBG-170) and campaigns (FBG-171) use. Others are refused with a code.
"""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.organizations.api_keys import ApiKeyManager
from apps.organizations.models import DeveloperApiKey, OrgPaymentSettings
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_membership, make_user

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
PS = '/api/v1/billing/payment-settings/'
KEYS = '/api/v1/external/keys/'


def client_for(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def code(r):
    return r.json()['error_info']['code']


class _Base(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.org_admin = make_user(role='client')
        make_membership(self.org_admin, self.org, role=M.Role.ORG_ADMIN)
        self.manager = make_user(role='client')
        make_membership(self.manager, self.org, role=M.Role.TEAM_MANAGER)
        self.agent_user, _ = make_agent(org=self.org)
        self.outsider = make_user(role='client')


@override_settings(CACHES=_LOCMEM)
class PaymentSettingsScopeTest(_Base):
    def test_org_admin_by_membership_reads_and_saves(self):
        c = client_for(self.org_admin, self.org)
        r = c.get(PS)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['gateway'], 'manual')
        r = c.patch(PS, {'gateway': 'safepay', 'safepay_merchant_key': ' mk_1 ', 'safepay_secret_key': 'sk_1',
                         'safepay_environment': 'production'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        ps = OrgPaymentSettings.objects.get(organization=self.org)
        self.assertEqual((ps.gateway, ps.safepay_merchant_key, ps.safepay_secret_key, ps.safepay_environment),
                         ('safepay', 'mk_1', 'sk_1', 'production'))
        r = c.get(PS)
        self.assertEqual(r.data['safepay_secret_key'], '__configured__')

    def test_legacy_developer_without_the_header_still_works(self):
        self.assertEqual(client_for(self.owner).get(PS).status_code, 200)

    def test_other_roles_are_refused_with_a_code(self):
        for user in (self.manager, self.agent_user, self.outsider):
            c = client_for(user)
            for r in (c.get(PS), c.patch(PS, {'gateway': 'manual'}, format='json')):
                self.assertEqual(r.status_code, 403, user.pk)
                self.assertEqual(code(r), 'payment_settings.forbidden')
        self.assertFalse(OrgPaymentSettings.objects.filter(organization=self.org).exists())

    def test_invalid_choices_are_refused_and_nothing_is_saved(self):
        c = client_for(self.org_admin, self.org)
        for body in ({'gateway': 'paypal'}, {'bsecure_environment': 'live'}, {'jazzcash_number': 'x' * 21},
                     {'gateway': ['safepay']}):
            r = c.patch(PS, body, format='json')
            self.assertEqual(r.status_code, 400, body)
            self.assertEqual(code(r), 'payment_settings.invalid')
        self.assertEqual(OrgPaymentSettings.objects.get(organization=self.org).gateway, 'manual')

    def test_blank_secret_keeps_the_stored_one(self):
        OrgPaymentSettings.objects.create(organization=self.org, bsecure_client_secret='keep')
        r = client_for(self.org_admin, self.org).patch(PS, {'bsecure_client_secret': ''}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(OrgPaymentSettings.objects.get(organization=self.org).bsecure_client_secret, 'keep')


@override_settings(CACHES=_LOCMEM)
class ApiKeyScopeTest(_Base):
    def test_org_admin_by_membership_lists_creates_and_revokes(self):
        c = client_for(self.org_admin, self.org)
        r = c.post(KEYS, {'name': 'CRM', 'scopes': ['leads:read']}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.data['token'].startswith('rtk_'))
        key = DeveloperApiKey.objects.get(pk=r.data['id'])
        self.assertEqual(key.organization, self.org)
        r = c.get(KEYS)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['id'] for row in r.data], [str(key.pk)])
        self.assertEqual(c.delete(f'{KEYS}{key.pk}/').status_code, 204)
        key.refresh_from_db()
        self.assertFalse(key.is_active)
        r = c.delete(f'{KEYS}{key.pk}/')
        self.assertEqual((r.status_code, code(r)), (404, 'api_keys.not_found'))

    def test_legacy_developer_without_the_header_still_works(self):
        self.assertEqual(client_for(self.owner).get(KEYS).status_code, 200)

    def test_other_roles_are_refused_with_a_code(self):
        _, key = ApiKeyManager.generate(organization=self.org, name='k', scopes=['leads:read'])
        for user in (self.manager, self.agent_user, self.outsider):
            c = client_for(user)
            for r in (c.get(KEYS), c.post(KEYS, {'name': 'x', 'scopes': ['leads:read']}, format='json'),
                      c.delete(f'{KEYS}{key.pk}/')):
                self.assertEqual(r.status_code, 403, user.pk)
                self.assertEqual(code(r), 'api_keys.forbidden')
        key.refresh_from_db()
        self.assertTrue(key.is_active)

    def test_another_organizations_key_is_not_found(self):
        other_owner, other_org = make_developer(phone='+923009990001')
        _, key = ApiKeyManager.generate(organization=other_org, name='theirs', scopes=['leads:read'])
        r = client_for(self.org_admin, self.org).delete(f'{KEYS}{key.pk}/')
        self.assertEqual(r.status_code, 404)
        key.refresh_from_db()
        self.assertTrue(key.is_active)

    def test_platform_admin_revokes_any_key_but_lists_none(self):
        _, key = ApiKeyManager.generate(organization=self.org, name='k', scopes=['leads:read'])
        admin = make_user(role='admin')
        c = client_for(admin)
        self.assertEqual(c.get(KEYS).status_code, 403)
        self.assertEqual(c.delete(f'{KEYS}{key.pk}/').status_code, 204)


# ── FBG-173: inventory feed actions for SCR-ORG-108 ──────────────────────────────

CONN = '/api/v1/inventory/connections/'
CONFLICTS = '/api/v1/inventory/conflicts/'


@override_settings(CACHES=_LOCMEM)
class InventoryActionsTest(_Base):
    def setUp(self):
        super().setUp()
        from apps.inventory.models import ExternalPlatformConnection, SyncConflictAlert
        from tests.factories import make_property
        self.conn = ExternalPlatformConnection.objects.create(org=self.org, platform='zameen', api_key='k')
        self.alert = SyncConflictAlert.objects.create(org=self.org, connection=self.conn,
                                                      property=make_property(org=self.org))

    def test_org_admin_by_membership_manages_connections(self):
        c = client_for(self.org_admin, self.org)
        r = c.get(CONN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['id'] for row in r.data['results']], [str(self.conn.pk)])
        self.assertEqual(r.data['results'][0]['api_key'], '••••••')
        r = c.post(CONN, {'platform': 'custom', 'base_url': 'https://feed.example.com', 'api_key': 'x'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)

    def test_other_roles_are_refused(self):
        for user in (self.manager, self.agent_user, self.outsider):
            c = client_for(user)
            self.assertEqual(c.get(CONN).status_code, 403, user.pk)
            self.assertEqual(c.post(f'{CONN}{self.conn.pk}/sync/').status_code, 403, user.pk)

    def test_test_reports_the_listing_count(self):
        from unittest.mock import patch
        with patch('apps.inventory.adapters.zameen.ZameenAdapter.poll_listings', return_value=[{'id': 1}]):
            r = client_for(self.org_admin, self.org).post(f'{CONN}{self.conn.pk}/test/')
        self.assertEqual((r.status_code, r.data['status'], r.data['listings']), (200, 'connected', 1))

    def test_test_does_not_echo_the_exception(self):
        from unittest.mock import patch
        with patch('apps.inventory.sync_engine._adapter_for', side_effect=RuntimeError('secret host 10.0.0.1')):
            r = client_for(self.org_admin, self.org).post(f'{CONN}{self.conn.pk}/test/')
        self.assertEqual(r.data['status'], 'error')
        self.assertNotIn('10.0.0.1', r.data['detail'])

    def test_logs_are_a_list(self):
        r = client_for(self.org_admin, self.org).get(f'{CONN}{self.conn.pk}/logs/')
        self.assertEqual((r.status_code, r.data), (200, []))

    def test_resolve_refuses_an_unknown_value_with_a_code(self):
        c = client_for(self.org_admin, self.org)
        r = c.patch(f'{CONFLICTS}{self.alert.pk}/resolve/', {'resolution': 'pending'}, format='json')
        self.assertEqual((r.status_code, code(r)), (400, 'inventory.invalid_resolution'))
        r = c.patch(f'{CONFLICTS}{self.alert.pk}/resolve/', {'resolution': 'internal_wins'}, format='json')
        self.assertEqual((r.status_code, r.data['resolution']), (200, 'internal_wins'))
        self.assertIsNotNone(r.data['resolved_at'])


# ── KI-148: an organization erases only its own customers ─────────────────────────

RTBF = '/api/v1/compliance/rtbf/initiate/'


@override_settings(CACHES=_LOCMEM)
class OrgErasureScopeTest(_Base):
    def test_org_admin_by_membership_cannot_erase_someone_elses_customer(self):
        from apps.compliance.models import DataDeletionRequest
        from tests.factories import make_lead, make_org
        stranger = make_user(role='client', phone='+923007770001')
        make_lead(stranger, make_org(name='Other'))
        from unittest.mock import patch
        with patch('apps.compliance.tasks.execute_rtbf_erasure.delay') as task:
            r = client_for(self.org_admin, self.org).post(RTBF, {'phone_e164': stranger.phone}, format='json')
        self.assertEqual((r.status_code, code(r)), (400, 'rtbf.unknown_customer'))
        task.assert_not_called()
        self.assertFalse(DataDeletionRequest.objects.filter(user=stranger).exists())

    def test_org_admin_erases_their_own_customer(self):
        from unittest.mock import patch
        from tests.factories import make_lead
        customer = make_user(role='client', phone='+923007770002')
        make_lead(customer, self.org)
        with patch('apps.compliance.tasks.execute_rtbf_erasure.delay') as task:
            r = client_for(self.org_admin, self.org).post(RTBF, {'phone_e164': customer.phone}, format='json')
        self.assertEqual(r.status_code, 202, r.content)
        task.assert_called_once()
