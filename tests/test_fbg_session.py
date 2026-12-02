"""FBG-001 / 035 / 021 / 039 — session bootstrap on auth/me/, locale and time zone, platform user management."""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import AuditLog
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_developer, make_membership, make_org, make_user
from tests.test_runtime import LOCMEM

ME = '/api/v1/auth/me/'
USERS = '/api/v1/auth/users/'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=LOCMEM)
class SessionBootstrapTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))

    def test_team_manager_with_client_account_sees_membership(self):
        manager = make_user()                                    # account type 'client', staff by membership
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        other = make_org(name='Second')
        make_membership(manager, other, role=M.Role.VIEWER)
        body = api(manager).get(ME).json()
        self.assertEqual(len(body['memberships']), 2)
        first = body['memberships'][0]
        self.assertEqual((first['organization_name'], first['role'], first['is_primary']),
                         ('Prime', 'team_manager', True))
        self.assertIn('feature_deal_lock', first['features'])
        self.assertEqual(body['active_organization_id'], str(self.org.pk))
        self.assertFalse(body['mfa_enabled'])
        self.assertFalse(body['mfa_required'])
        self.assertEqual(body['moderator_markets'], [])
        self.assertIn('features', body)
        # the header switches the active organization
        body = api(manager, other).get(ME).json()
        self.assertEqual(body['active_organization_id'], str(other.pk))

    def test_owner_must_use_mfa_and_inactive_memberships_are_hidden(self):
        left = make_org(name='Old')
        make_membership(self.owner, left, role=M.Role.AGENT, is_active=False)
        body = api(self.owner).get(ME).json()
        self.assertTrue(body['mfa_required'])
        self.assertEqual([m['organization_name'] for m in body['memberships']], ['Prime'])
        self.assertEqual(body['memberships'][0]['role'], 'owner')

    def test_market_moderator(self):
        from apps.markets.models import Market
        from apps.moderation.models import MarketModerator
        mod = make_user()
        MarketModerator.objects.create(user=mod, market=Market.objects.get(code='AE'))
        body = api(mod).get(ME).json()
        self.assertEqual((body['moderator_markets'], body['is_global_moderator']), (['AE'], False))
        admin = make_user(role='admin', platform_role='ops_admin')
        body = api(admin).get(ME).json()
        self.assertEqual((body['platform_role'], body['is_global_moderator']), ('ops_admin', True))

    def test_locale_and_time_zone(self):
        c = api(self.owner)
        r = c.patch(ME, {'locale': 'ur', 'time_zone': 'Asia/Dubai'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['locale'], r.json()['time_zone'], r.json()['effective_time_zone']),
                         ('ur', 'Asia/Dubai', 'Asia/Dubai'))
        self.assertEqual(c.patch(ME, {'locale': 'de'}, format='json').status_code, 400)
        self.assertEqual(c.patch(ME, {'time_zone': 'Mars/Base'}, format='json').status_code, 400)
        self.assertEqual(c.patch(ME, {'platform_role': 'super_admin'}, format='json').json()['platform_role'], None)
        r = c.patch(ME, {'time_zone': ''}, format='json')
        self.assertEqual(r.json()['effective_time_zone'], 'Asia/Karachi')      # back to the org's market


@override_settings(CACHES=LOCMEM)
class PlatformUserManagementTest(TestCase):
    def setUp(self):
        cache.clear()
        self.sa = make_user(role='admin', platform_role='super_admin')
        self.ops = make_user(role='admin', platform_role='ops_admin')
        self.support = make_user(role='admin', platform_role='support_admin')
        self.owner, self.org = make_developer(org=make_org(name='Prime'))

    def test_detail_lists_memberships(self):
        body = api(self.support).get(f'{USERS}{self.owner.pk}/').json()
        self.assertEqual(body['memberships'][0]['role'], 'owner')
        self.assertIn('platform_role', body)
        self.assertEqual(api(self.owner).get(f'{USERS}{self.owner.pk}/').status_code, 403)

    def test_platform_role_grant_and_revoke(self):
        url = f'{USERS}{self.support.pk}/platform-role/'
        self.assertEqual(api(self.ops).patch(url, {'platform_role': 'ai_admin'}, format='json').status_code, 403)
        r = api(self.sa).patch(url, {'platform_role': 'ai_admin', 'reason': 'rota'}, format='json')
        self.assertEqual(r.json()['platform_role'], 'ai_admin')
        self.assertTrue(AuditLog.objects.filter(target_id=str(self.support.pk), action='config').exists())
        self.assertIsNone(api(self.sa).patch(url, {'platform_role': None}, format='json').json()['platform_role'])
        bad = api(self.sa).patch(f'{USERS}{self.owner.pk}/platform-role/', {'platform_role': 'ops_admin'}, format='json')
        self.assertEqual(bad.status_code, 400)
        own = api(self.sa).patch(f'{USERS}{self.sa.pk}/platform-role/', {'platform_role': None}, format='json')
        self.assertEqual(own.status_code, 400)
        # the list never writes it
        api(self.sa).patch(f'{USERS}{self.support.pk}/', {'platform_role': 'super_admin'}, format='json')
        self.support.refresh_from_db()
        self.assertIsNone(self.support.platform_role)

    def test_mfa_reset_and_deactivate(self):
        from apps.users.models import User
        User.objects.filter(pk=self.owner.pk).update(mfa_enabled=True)
        url = f'{USERS}{self.owner.pk}/mfa-reset/'
        self.assertEqual(api(self.support).post(url, {'reason': 'x'}, format='json').status_code, 403)
        self.assertEqual(api(self.ops).post(url, {}, format='json').status_code, 400)
        r = api(self.ops).post(url, {'reason': 'lost phone'}, format='json')
        self.assertEqual((r.status_code, r.json()['mfa_enabled']), (200, False))
        self.assertEqual(api(self.ops).post(url, {'reason': 'again'}, format='json').status_code, 409)
        d = api(self.ops).post(f'{USERS}{self.owner.pk}/deactivate/', {'reason': 'fraud report'}, format='json')
        self.assertEqual((d.status_code, d.json()['is_active']), (200, False))
        self.assertTrue(AuditLog.objects.filter(target_id=str(self.owner.pk), action='ban').exists())
        self.assertEqual(api(self.ops).post(f'{USERS}{self.ops.pk}/deactivate/', {'reason': 'x'},
                                            format='json').status_code, 400)
