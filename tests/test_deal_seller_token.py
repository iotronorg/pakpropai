"""KI-104: the seller confirmation code is stored as a keyed hash and checked in constant time."""
import importlib

from django.apps import apps as django_apps
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.crypto import blind_index
from apps.escrow.models import EscrowDeal
from tests.factories import make_agent, make_property, make_user

CODE = 'A1B2C3D4'


class SellerTokenModelTest(TestCase):
    def setUp(self):
        self.deal = EscrowDeal.objects.create(
            property=make_property(), buyer=make_user(), token_amount=25_000,
            seller_token_hash=EscrowDeal.hash_seller_token(CODE),
        )

    def test_stores_hash_not_code(self):
        self.deal.refresh_from_db()
        self.assertEqual(len(self.deal.seller_token_hash), 64)
        self.assertNotIn(CODE, self.deal.seller_token_hash)
        with connection.cursor() as cur:
            cur.execute('SELECT seller_confirmation_token FROM escrow_deals WHERE id = %s', [self.deal.pk])
            self.assertEqual(cur.fetchone()[0], blind_index(CODE))

    def test_check_accepts_code_case_and_spaces(self):
        self.assertTrue(self.deal.check_seller_token(CODE))
        self.assertTrue(self.deal.check_seller_token(' a1b2c3d4 '))

    def test_check_refuses_wrong_empty_or_the_hash_itself(self):
        self.assertFalse(self.deal.check_seller_token('A1B2C3D5'))
        self.assertFalse(self.deal.check_seller_token(''))
        self.assertFalse(self.deal.check_seller_token(self.deal.seller_token_hash))

    def test_no_stored_hash_never_matches(self):
        self.deal.seller_token_hash = ''
        self.assertFalse(self.deal.check_seller_token(''))
        self.assertFalse(self.deal.check_seller_token(CODE))

    def test_plain_code_from_old_pod_still_checks(self):
        """A pre-KI-104 pod may write the plain code during the rollout."""
        self.deal.seller_token_hash = CODE
        self.assertTrue(self.deal.check_seller_token(CODE.lower()))
        self.assertFalse(self.deal.check_seller_token('FFFFFFFF'))

    def test_migration_hashes_plain_codes_and_keeps_hashes(self):
        plain = EscrowDeal.objects.create(property=make_property(), buyer=make_user(), token_amount=25_000)
        EscrowDeal.objects.filter(pk=plain.pk).update(seller_token_hash='deadbeef')
        mod = importlib.import_module('apps.escrow.migrations.0009_hash_seller_token')
        mod._hash_existing(django_apps, None)
        plain.refresh_from_db()
        self.deal.refresh_from_db()
        self.assertEqual(plain.seller_token_hash, blind_index('DEADBEEF'))
        self.assertTrue(plain.check_seller_token('deadbeef'))
        self.assertEqual(self.deal.seller_token_hash, blind_index(CODE))


class SellerConfirmViewTest(TestCase):
    def setUp(self):
        self.seller = make_user(role='client')
        self.agent_user, self.agent = make_agent()
        self.deal = EscrowDeal.objects.create(
            property=make_property(owner=self.seller), buyer=make_user(), token_amount=25_000,
            agent=self.agent, seller_token_hash=EscrowDeal.hash_seller_token(CODE),
        )
        self.client = APIClient()
        self.url = reverse('deal-seller-confirm', args=[self.deal.pk])

    def _post(self, user, token):
        self.client.force_authenticate(user)
        return self.client.post(self.url, {'token': token}, format='json')

    def test_right_code_confirms(self):
        r = self._post(self.seller, CODE.lower())
        self.assertEqual(r.status_code, 200, r.data)
        self.deal.refresh_from_db()
        self.assertTrue(self.deal.seller_confirmed)

    def test_wrong_code_refused(self):
        r = self._post(self.agent_user, 'FFFFFFFF')
        self.assertEqual(r.status_code, 400)
        self.deal.refresh_from_db()
        self.assertFalse(self.deal.seller_confirmed)

    def test_agent_must_send_the_code_seller_and_admin_need_not(self):
        """KI-140 (owner decision 2026-11-30)."""
        r = self._post(self.agent_user, '')
        self.assertEqual((r.status_code, r.data.get('code')), (400, 'seller_code_required'))
        self.deal.refresh_from_db()
        self.assertFalse(self.deal.seller_confirmed)
        self.assertEqual(self._post(self.agent_user, CODE).status_code, 200)
        for who in (self.seller, make_user(role='admin')):
            EscrowDeal.objects.filter(pk=self.deal.pk).update(seller_confirmed=False)
            self.assertEqual(self._post(who, '').status_code, 200, who.role)

    def test_submitting_the_stored_hash_is_refused(self):
        r = self._post(self.seller, self.deal.seller_token_hash)
        self.assertEqual(r.status_code, 400)


class DealLockVisibilityTest(TestCase):
    """KI-101: a deal lock only targets a listing the buyer can see, not merely is_active."""

    def setUp(self):
        from datetime import timedelta

        from django.utils import timezone

        from tests.factories import enable_feature
        enable_feature('feature_deal_lock')
        self.buyer = make_user(role='client')
        self.visible = make_property(owner=make_user(role='client'))
        self.expired = make_property(owner=make_user(role='client'), expires_at=timezone.now() - timedelta(days=1))
        self.sandbox = make_property()             # platform demo listing: sandbox (ADR-002)
        self.client = APIClient()
        self.client.force_authenticate(self.buyer)

    def _api(self, prop):
        return self.client.post(reverse('deal-initiate'), {
            'property_id': str(prop.pk), 'token_amount': 25_000, 'payment_gateway': 'manual',
        }, format='json')

    def _tool(self, prop):
        from apps.ai import confirmation
        from apps.ai._tools_context import set_context
        from apps.ai._tools_deals import initiate_deal_lock
        from apps.ai.models import PendingAction
        set_context(self.buyer, self.buyer.phone, org=None)
        try:
            result = initiate_deal_lock(property_id=str(prop.pk), token_amount=25_000, payment_method='manual')
            if result.get('confirmation_required'):
                result = confirmation.confirm(PendingAction.objects.get(pk=result['pending_action_id']), 'message')
            return result
        finally:
            set_context(None, '', org=None)

    def test_api_refuses_hidden_listings(self):
        self.assertTrue(self.sandbox.is_active and self.expired.is_active)
        for prop in (self.expired, self.sandbox):
            r = self._api(prop)
            self.assertEqual(r.status_code, 400, r.data)
            self.assertIn('property_id', r.data)
        self.assertFalse(EscrowDeal.objects.exists())

    def test_api_accepts_visible_listing(self):
        r = self._api(self.visible)
        self.assertEqual(r.status_code, 201, r.data)

    def test_tool_refuses_hidden_listings(self):
        for prop in (self.expired, self.sandbox):
            result = self._tool(prop)
            self.assertFalse(result.get('success'), result)
        self.assertFalse(EscrowDeal.objects.exists())

    def test_tool_accepts_visible_listing(self):
        self._tool(self.visible)
        self.assertTrue(EscrowDeal.objects.filter(property=self.visible).exists())
