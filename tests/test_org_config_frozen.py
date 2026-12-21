"""KI-128: an organization cannot switch a frozen module (deal lock) on; its feature list shows the platform value."""
from django.core.cache import cache
from rest_framework.test import APIClient, APITestCase

from apps.config.services import SystemConfigService
from apps.organizations.models import OrganizationConfig
from apps.organizations.services import OrgConfigService
from tests.factories import make_developer, make_user

ME = '/api/v1/organizations/me/config/'
ADMIN = lambda pk: f'/api/v1/organizations/{pk}/config/'


class FrozenOrgConfigTest(APITestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org_name='Frozen Org')
        self.admin = make_user(role='admin')

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def test_owner_cannot_switch_deal_lock_on(self):
        r = self.client_for(self.owner).patch(ME, {'feature_deal_lock': True, 'feature_property_audit': True},
                                              format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error_info']['code'], 'organizations.platform_only_key')
        self.assertIn('feature_deal_lock', r.data['detail'])
        # Nothing was written, not even the allowed key sent with it.
        self.assertFalse(OrganizationConfig.objects.filter(organization=self.org).exists())

    def test_platform_admin_cannot_switch_it_on_for_one_org_either(self):
        r = self.client_for(self.admin).patch(ADMIN(self.org.pk), {'feature_deal_lock': 'yes'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error_info']['code'], 'organizations.platform_only_key')

    def test_false_and_reset_still_work(self):
        c = self.client_for(self.owner)
        r = c.patch(ME, {'feature_deal_lock': False}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertIs(r.data['features']['feature_deal_lock'], False)
        self.assertEqual(c.delete(f'{ME}feature_deal_lock/').status_code, 200)

    def test_feature_list_shows_the_platform_value_over_an_old_org_row(self):
        # A row written before the fix (or in the Django admin) no longer shows deal lock as on.
        OrganizationConfig.objects.create(organization=self.org, key='feature_deal_lock', value='true')
        r = self.client_for(self.owner).get(ME)
        self.assertEqual(r.status_code, 200)
        self.assertIs(r.data['features']['feature_deal_lock'], False)
        self.assertEqual(r.data['platform_only_keys'], ['feature_deal_lock'])
        self.assertIn('feature_deal_lock', r.data['allowed_keys'])
        # When the platform lifts the freeze, every organization shows it on.
        SystemConfigService.set('feature_deal_lock', 'true')
        cache.clear()
        self.assertIs(OrgConfigService.get_features(self.org)['feature_deal_lock'], True)

    def test_service_refuses_true(self):
        with self.assertRaisesMessage(ValueError, 'whole platform'):
            OrgConfigService.set(self.org, 'feature_deal_lock', 'true')
        OrgConfigService.set(self.org, 'feature_deal_lock', 'false')   # allowed

    def test_other_keys_still_override(self):
        r = self.client_for(self.owner).patch(ME, {'feature_property_audit': True}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertIs(r.data['features']['feature_property_audit'], True)

    def test_platform_only_keys_are_frozen_flags(self):
        from apps.core.release_checks import FROZEN_FLAGS
        self.assertLessEqual(OrganizationConfig.PLATFORM_ONLY_KEYS, OrganizationConfig.ALLOWED_KEYS)
        # Every frozen flag an organization may name is platform-only.
        self.assertEqual(OrganizationConfig.ALLOWED_KEYS & set(FROZEN_FLAGS), OrganizationConfig.PLATFORM_ONLY_KEYS)
