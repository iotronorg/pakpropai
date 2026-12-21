"""
T-5101 (KI-098; owner 2026-11-30: Stripe for AE/GB/US/CA, manual KYC): provider keys come from
the environment through settings, Admin → Setup still wins, a billing key never turns on the
identity vendor, and check_release reports the Stripe setup.
"""
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.config.models import SystemConfig
from apps.config.services import stripe_secret_key
from apps.core import release_checks as rc


def _finding(code, environment='production'):
    return next((f for f in rc.check_settings(environment) if f.code == code), None)


class ProviderSettingsTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_settings_are_defined(self):
        for name in ('STRIPE_SECRET_KEY', 'STRIPE_WEBHOOK_SECRET', 'STRIPE_DEAL_LOCK_WEBHOOK_SECRET',
                     'STRIPE_IDENTITY_WEBHOOK_SECRET', 'STRIPE_PRICE_BASIC_GBP', 'STRIPE_PRICE_ENTERPRISE_CAD',
                     'JUMIO_API_TOKEN', 'ONFIDO_API_TOKEN'):
            self.assertTrue(hasattr(settings, name), name)
        self.assertEqual(settings.STRIPE_MARKETS, ['AE', 'GB', 'US', 'CA'])
        self.assertFalse(settings.STRIPE_IDENTITY_ENABLED)

    @override_settings(STRIPE_SECRET_KEY='sk_test_env')
    def test_env_key_is_used_and_admin_setup_wins(self):
        self.assertEqual(stripe_secret_key(), 'sk_test_env')
        SystemConfig.objects.update_or_create(key='stripe_secret_key', defaults={'value': 'sk_test_db'})
        cache.clear()
        self.assertEqual(stripe_secret_key(), 'sk_test_db')

    @override_settings(STRIPE_SECRET_KEY='sk_test_env')
    def test_billing_key_does_not_turn_on_identity_checks(self):
        from apps.verification.providers.stripe_identity_provider import StripeIdentityProvider
        self.assertFalse(StripeIdentityProvider().is_configured())
        with override_settings(STRIPE_IDENTITY_ENABLED=True):
            self.assertTrue(StripeIdentityProvider().is_configured())

    def test_release_check_reports_stripe(self):
        with override_settings(STRIPE_SECRET_KEY=''):
            cache.clear()
            f = _finding('settings.STRIPE')
            self.assertEqual(f.level, rc.WARN)
            self.assertIn('AE, GB, US, CA', f.message)
        with override_settings(STRIPE_SECRET_KEY='sk_live_x', STRIPE_WEBHOOK_SECRET=''):
            cache.clear()
            self.assertEqual(_finding('settings.STRIPE_WEBHOOK_SECRET').level, rc.FAIL)
        with override_settings(STRIPE_SECRET_KEY='sk_test_x', STRIPE_WEBHOOK_SECRET='whsec_x'):
            cache.clear()
            self.assertEqual(_finding('settings.STRIPE_LIVE_KEY').level, rc.FAIL)
            self.assertEqual(_finding('settings.STRIPE_LIVE_KEY', 'staging').level, rc.OK)
