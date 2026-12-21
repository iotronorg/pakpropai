"""QA engagement 2026-12-16: in-organization roles."""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.escrow.models import EscrowDeal
from apps.leads.models import Lead
from apps.organizations.models import OrganizationMembership as M
from apps.verification.models import Verification
from tests.factories import make_deal, make_developer, make_lead, make_property, make_user


class DemotedOwnerTest(TestCase):
    """
    QA-BE-027: a developer account was full staff (owner) of its organization whenever the request named
    none (no X-Organization-ID). The old owner keeps a developer account after an ownership transfer
    (ADR-021); demoted to viewer, they kept owner rights over billing, deal locks, leads and verification.
    """

    def setUp(self):
        self.old_owner, self.org = make_developer()
        self.new_owner = make_user(phone='+923009998877', role='developer')
        M.objects.create(user=self.new_owner, organization=self.org, role='owner', is_active=True)
        M.objects.filter(user=self.old_owner, organization=self.org).update(role='viewer')
        self.prop = make_property(org=self.org)
        self.buyer = make_user(phone='+923001112299')
        self.lead = make_lead(self.buyer, org=self.org)
        self.deal = make_deal(self.buyer, self.prop)
        self.api = APIClient()

    def as_(self, user):
        self.api.force_authenticate(user)
        return self.api

    def test_demoted_owner_without_header_has_viewer_rights_only(self):
        c = self.as_(self.old_owner)
        self.assertEqual(c.patch('/api/v1/billing/payment-settings/', {}, format='json').status_code, 403)
        self.assertEqual(c.patch(f'/api/v1/deals/lock/{self.deal.pk}/cancel/', {}, format='json').status_code, 403)
        self.assertIn(c.patch(f'/api/v1/leads/{self.lead.pk}/', {'notes': 'x'}, format='json').status_code,
                      (403, 404))
        self.assertIn(c.post(f'/api/v1/properties/{self.prop.pk}/request_verification/').status_code, (403, 404))
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.status, EscrowDeal.Status.INITIATED)
        self.assertFalse(Verification.objects.filter(property=self.prop).exists())
        self.assertNotEqual(Lead.objects.get(pk=self.lead.pk).notes if hasattr(Lead, 'notes') else None, 'x')

    def test_the_owner_still_can_without_header(self):
        c = self.as_(self.new_owner)
        self.assertEqual(c.patch('/api/v1/billing/payment-settings/', {}, format='json').status_code, 200)
        self.assertEqual(c.post(f'/api/v1/properties/{self.prop.pk}/request_verification/').status_code, 201)
        self.assertEqual(c.patch(f'/api/v1/deals/lock/{self.deal.pk}/cancel/', {}, format='json').status_code, 200)

    def test_shared_helper_reports_the_membership_role(self):
        from apps.core.scope import org_role
        self.assertEqual(org_role(self.old_owner)[1], 'viewer')
        self.assertEqual(org_role(self.new_owner)[1], 'owner')
