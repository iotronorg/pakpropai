"""QA engagement 2026-12-15, verification review."""
import io

from django.test import TestCase
from django.utils import timezone
from pypdf import PdfReader

from apps.verification.certificate import generate_trust_certificate
from apps.verification.models import Verification
from tests.factories import make_developer, make_property, make_scan, make_user


def _text(pdf: bytes) -> str:
    return ' '.join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)


class PublicCertificateNoPhoneTest(TestCase):
    """QA-BE-021: the public trust certificate printed a reviewer's phone number when they had no name."""

    def certificate(self, reviewer):
        dev, org = make_developer()
        _, v = make_scan(make_property(org=org), dev)
        v.status, v.verified_at, v.signal_score, v.reviewer = Verification.Status.PASSED, timezone.now(), 85, reviewer
        v.save()
        return _text(generate_trust_certificate(v))

    def test_unnamed_reviewer_is_named_by_role(self):
        reviewer = make_user(phone='+923001112233', role='admin')
        reviewer.name = ''
        reviewer.save(update_fields=['name'])
        text = self.certificate(reviewer)
        self.assertNotIn('3001112233', text.replace(' ', ''))
        self.assertIn('RealTron AI reviewer', text)

    def test_named_reviewer_keeps_their_name(self):
        reviewer = make_user(phone='+923001112244', role='admin')
        reviewer.name = 'Sana Reviewer'
        reviewer.save(update_fields=['name'])
        self.assertIn('Sana Reviewer', self.certificate(reviewer))


class DocumentScanAdminRoleTest(TestCase):
    """QA-BE-022: any admin account read every organization's document scans; now the verification desk only
    (ops, compliance, super), as for the verification queue (KI-159)."""

    def setUp(self):
        from rest_framework.test import APIClient
        dev, org = make_developer()
        self.scan, _ = make_scan(make_property(org=org), dev)
        self.client_for = lambda user: (lambda c: (c.force_authenticate(user), c)[1])(APIClient())

    def admin(self, role):
        return make_user(role='admin', platform_role=role, is_staff=True)

    def test_admins_without_the_verification_role_are_refused(self):
        for role in ('ai_admin', 'billing_admin', 'support_admin', None):
            c = self.client_for(self.admin(role))
            self.assertEqual(c.get('/api/v1/verification/documents/').status_code, 403, role)
            self.assertEqual(c.get(f'/api/v1/verification/documents/{self.scan.pk}/').status_code, 403, role)

    def test_the_verification_desk_reads_them(self):
        for role in ('ops_admin', 'compliance_admin', 'super_admin'):
            c = self.client_for(self.admin(role))
            self.assertEqual(c.get('/api/v1/verification/documents/').data['count'], 1, role)
            self.assertEqual(c.get(f'/api/v1/verification/documents/{self.scan.pk}/').status_code, 200, role)


class ListingWritesAdminRoleTest(TestCase):
    """QA-BE-023: any admin account (AI, billing, support, none) could delete any organization's listing and
    create listings; now listing staff only (super, ops: FBG-109), as editing already was."""

    def setUp(self):
        from rest_framework.test import APIClient
        _, self.org = make_developer()
        self.prop = make_property(org=self.org)
        self.client_for = lambda user: (lambda c: (c.force_authenticate(user), c)[1])(APIClient())

    def admin(self, role):
        return make_user(role='admin', platform_role=role, is_staff=True)

    def test_other_admins_cannot_delete_or_create(self):
        from apps.properties.models import Property
        for role in ('ai_admin', 'billing_admin', 'support_admin', 'compliance_admin', None):
            c = self.client_for(self.admin(role))
            self.assertIn(c.delete(f'/api/v1/properties/{self.prop.pk}/').status_code, (403, 404), role)
            self.assertEqual(c.post('/api/v1/properties/', {'title': 'X', 'organization': str(self.org.pk)},
                                    format='json').status_code, 403, role)
        self.assertTrue(Property.objects.filter(pk=self.prop.pk).exists())

    def test_listing_staff_still_delete_and_pass_the_create_check(self):
        from apps.properties.models import Property
        c = self.client_for(self.admin('ops_admin'))
        self.assertEqual(c.post('/api/v1/properties/', {'title': 'X', 'organization': str(self.org.pk)},
                                format='json').status_code, 400)        # past the permission, missing fields
        self.assertEqual(c.delete(f'/api/v1/properties/{self.prop.pk}/').status_code, 204)
        self.assertFalse(Property.objects.filter(pk=self.prop.pk).exists())


class OwnershipTransferAdminRoleTest(TestCase):
    """QA-BE-024 (P1): any admin account (AI, billing, support, none) could make any member the owner of
    any organization; now only admins who may change organizations (super, ops)."""

    def setUp(self):
        from rest_framework.test import APIClient
        from apps.organizations.models import OrganizationMembership
        self.M = OrganizationMembership
        self.dev, self.org = make_developer()
        self.member = self.M.objects.create(user=make_user(phone='+923009998877', role='developer'),
                                            organization=self.org, role='org_admin', is_active=True)
        self.client_for = lambda user: (lambda c: (c.force_authenticate(user), c)[1])(APIClient())

    def transfer(self, role):
        c = self.client_for(make_user(role='admin', platform_role=role, is_staff=True))
        return c.post(f'/api/v1/organizations/{self.org.pk}/ownership/transfer/',
                      {'membership_id': self.member.pk}, format='json')

    def test_other_admins_cannot_transfer(self):
        for role in ('ai_admin', 'billing_admin', 'support_admin', 'compliance_admin', None):
            self.assertEqual(self.transfer(role).status_code, 403, role)
        self.assertEqual(self.M.objects.get(pk=self.member.pk).role, 'org_admin')
        self.assertEqual(self.M.objects.get(user=self.dev, organization=self.org).role, 'owner')

    def test_ops_admin_can(self):
        self.assertEqual(self.transfer('ops_admin').status_code, 200)
        self.assertEqual(self.M.objects.get(pk=self.member.pk).role, 'owner')

    def test_membership_rule_itself_refuses_other_admins(self):
        from apps.organizations.membership import PLATFORM_ADMIN, actor_role
        self.assertIsNone(actor_role(make_user(role='admin', platform_role='ai_admin', is_staff=True), self.org.pk))
        self.assertEqual(actor_role(make_user(role='admin', platform_role='super_admin', is_staff=True),
                                    self.org.pk), PLATFORM_ADMIN)


class ListingPrivateFieldsAdminRoleTest(TestCase):
    """QA-BE-025: any admin account saw a listing's private fields (seller phone, raw documents, AI analysis,
    exact point); now listing staff (super, ops), the owner and the listing's organization only."""

    def setUp(self):
        from rest_framework.test import APIClient
        from apps.properties.models import Property
        _, org = make_developer()
        self.prop = make_property(org=org)
        Property.objects.filter(pk=self.prop.pk).update(raw_docs={'deed': 'scan text'})
        self.client_for = lambda user: (lambda c: (c.force_authenticate(user), c)[1])(APIClient())

    def detail(self, role):
        r = self.client_for(make_user(role='admin', platform_role=role, is_staff=True)).get(
            f'/api/v1/properties/{self.prop.pk}/')
        self.assertEqual(r.status_code, 200, role)
        return r.data

    def test_other_admins_do_not_see_private_fields(self):
        for role in ('ai_admin', 'billing_admin', 'support_admin', None):
            data = self.detail(role)
            self.assertIsNone(data.get('raw_docs'), role)
            self.assertIsNone(data.get('ai_analysis'), role)

    def test_listing_staff_do(self):
        for role in ('ops_admin', 'super_admin'):
            data = self.detail(role)
            self.assertEqual(data.get('raw_docs'), {'deed': 'scan text'}, role)


class AgentFiguresAdminRoleTest(TestCase):
    """QA-BE-026: any admin account read every agent's figures and the platform leaderboard; now the
    people readers (super, ops, compliance, support: FBG-108), as for the agent pages themselves."""

    def setUp(self):
        from rest_framework.test import APIClient
        from apps.agents.models import Agent
        from tests.factories import make_agent
        _, org = make_developer()
        make_agent(org=org)
        self.agent = Agent.objects.get(organization=org)
        self.client_for = lambda user: (lambda c: (c.force_authenticate(user), c)[1])(APIClient())

    def codes(self, role):
        c = self.client_for(make_user(role='admin', platform_role=role, is_staff=True))
        return (c.get('/api/v1/agents/leaderboard/').status_code,
                c.get(f'/api/v1/agents/{self.agent.pk}/stats/').status_code)

    def test_other_admins_are_refused(self):
        for role in ('ai_admin', 'billing_admin', None):
            self.assertEqual(self.codes(role), (403, 403), role)

    def test_people_readers_read_them(self):
        for role in ('ops_admin', 'compliance_admin', 'support_admin', 'super_admin'):
            self.assertEqual(self.codes(role), (200, 200), role)

    def test_only_people_writers_set_another_agents_availability(self):
        for role, code in (('ai_admin', 403), ('support_admin', 403), (None, 403), ('ops_admin', 200)):
            c = self.client_for(make_user(role='admin', platform_role=role, is_staff=True))
            r = c.patch(f'/api/v1/agents/{self.agent.pk}/availability/', {'availability_status': 'busy'}, format='json')
            self.assertEqual(r.status_code, code, role)

    def test_only_the_verification_desk_opens_a_verification_for_others(self):
        from apps.verification.models import Verification
        prop = make_property(org=self.agent.organization)
        for role in ('ai_admin', 'billing_admin', 'support_admin', None):
            c = self.client_for(make_user(role='admin', platform_role=role, is_staff=True))
            self.assertEqual(c.post(f'/api/v1/properties/{prop.pk}/request_verification/').status_code, 403, role)
        self.assertFalse(Verification.objects.filter(property=prop).exists())
        c = self.client_for(make_user(role='admin', platform_role='compliance_admin', is_staff=True))
        self.assertEqual(c.post(f'/api/v1/properties/{prop.pk}/request_verification/').status_code, 201)


class MarketplaceAdminRoleTest(TestCase):
    """QA-BE-026: any admin account read every organization's commission ledger (frozen syndication feature);
    now super and ops admins, as for deals (KI-159)."""

    def test_only_super_and_ops_read_the_whole_ledger(self):
        from rest_framework.test import APIClient
        from apps.marketplace.views import _is_admin
        for role, expected in (('ai_admin', False), ('billing_admin', False), ('support_admin', False), (None, False),
                               ('ops_admin', True), ('super_admin', True)):
            self.assertEqual(_is_admin(make_user(role='admin', platform_role=role, is_staff=True)), expected, role)
        c = APIClient()
        c.force_authenticate(make_user(role='admin', platform_role='ai_admin', is_staff=True))
        self.assertEqual(c.get('/api/v1/marketplace/ledger/verify-chain/?org=00000000-0000-0000-0000-000000000000'
                               ).status_code, 403)
