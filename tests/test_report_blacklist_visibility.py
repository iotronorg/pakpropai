"""KI-101 (owner decision 2026-11-30): a fraud report names a blacklisted owner only to staff and the listing's org."""
from django.core.cache import cache
from django.test import TestCase

from apps.organizations.models import OrganizationMembership
from apps.reports.models import Report
from apps.reports.tasks import _content_fraud_check
from apps.verification.models import FraudBlacklist
from tests.factories import make_agent, make_client, make_developer, make_membership, make_property, make_user


class BlacklistVisibilityTest(TestCase):
    def setUp(self):
        cache.clear()
        self.seller = make_client()
        self.dev, self.org = make_developer(org_name='Lister Org')
        self.prop = make_property(org=self.org, owner=self.seller, listing_owner_type='organization')
        FraudBlacklist.objects.create(token=self.seller.phone)

    def _content(self, user):
        return _content_fraud_check(Report(user=user, property=self.prop, report_type='fraud_check'))

    def test_staff_and_own_org_see_the_owner_flag(self):
        agent_user, _ = make_agent(org=self.org)
        for user in (make_user(role='admin'), self.dev, agent_user):
            with self.subTest(role=user.role):
                c = self._content(user)
                self.assertIs(c['owner_blacklisted'], True)
                self.assertNotIn('support_review', c)
                self.assertIn('Owner phone is blacklisted', c['risk_summary'])

    def test_anyone_else_gets_a_neutral_review_line(self):
        _, other_org = make_developer(org_name='Other Org')
        outsider = make_user(role='developer')
        make_membership(outsider, other_org, role=OrganizationMembership.Role.OWNER)
        former = make_user(role='agent')
        make_membership(former, self.org, is_active=False)
        for user in (make_client(), self.seller, outsider, former, None):
            with self.subTest(user=getattr(user, 'role', None)):
                c = self._content(user)
                self.assertNotIn('owner_blacklisted', c)          # not even as an empty PDF row
                self.assertTrue(c['support_review'])
                self.assertNotIn('blacklist', c['risk_summary'].lower())
                self.assertIn('contact support', c['risk_summary'])

    def test_clean_owner_says_nothing_to_anyone(self):
        FraudBlacklist.objects.all().delete()
        cache.clear()
        c = self._content(make_client())
        self.assertFalse(c['support_review'])
        self.assertNotIn('contact support', c['risk_summary'])
