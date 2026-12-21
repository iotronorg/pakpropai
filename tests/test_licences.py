"""
T-5014 (owner 2026-11-30): in AE, publishing needs the listing permit, the agent's BRN and the
agency's ORN — format-checked, behind LICENCE_REQUIRED_MARKETS (off until launch).
"""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.agents.models import Agent
from apps.markets import licensing as L
from apps.properties.lifecycle import publish_problems
from apps.properties.models import Property
from tests.factories import make_agent, make_developer, make_property


class LicenceRulesTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.org.country = 'AE'
        self.org.save()
        _, self.agent = make_agent(org=self.org)

    def listing(self, permit='7114213900', **kw):
        p = make_property(org=self.org, country='AE', city='Dubai', location='Dubai Marina', currency='AED', **kw)
        Property.objects.filter(pk=p.pk).update(attributes={'rera_permit_number': permit} if permit else {},
                                                assigned_agent=self.agent)
        return Property.objects.select_related('assigned_agent', 'organization').get(pk=p.pk)

    def test_off_until_the_market_is_listed(self):
        self.assertEqual(L.problems(self.listing(permit='')), {})

    @override_settings(LICENCE_REQUIRED_MARKETS=['AE'])
    def test_all_three_are_required_in_ae(self):
        got = publish_problems(self.listing(permit=''))
        self.assertEqual({'attributes.rera_permit_number', 'assigned_agent', 'organization.license_number'},
                         set(got) & {'attributes.rera_permit_number', 'assigned_agent', 'organization.license_number'})
        Agent.objects.filter(pk=self.agent.pk).update(license_number='45123')
        self.org.license_number = '12345'
        self.org.save()
        self.assertEqual(L.problems(self.listing()), {})

    @override_settings(LICENCE_REQUIRED_MARKETS=['AE'])
    def test_formats_are_checked(self):
        Agent.objects.filter(pk=self.agent.pk).update(license_number='BRN-abc')
        self.org.license_number = '12345'
        self.org.save()
        got = L.problems(self.listing(permit='x'))
        self.assertIn('attributes.rera_permit_number', got)
        self.assertIn('assigned_agent', got)
        self.assertNotIn('organization.license_number', got)

    @override_settings(LICENCE_REQUIRED_MARKETS=['AE'])
    def test_pk_listings_are_unaffected(self):
        p = make_property(org=self.org)
        self.assertEqual(L.problems(p), {})

    def test_public_numbers_in_ae_only(self):
        Agent.objects.filter(pk=self.agent.pk).update(license_number='45123')
        self.org.license_number = '12345'
        self.org.save()
        self.assertEqual(L.public(self.listing()), {'permit': '7114213900', 'agent_brn': '45123', 'agency_orn': '12345'})
        self.assertIsNone(L.public(make_property(org=self.org)))

    def test_org_api_checks_the_orn_format(self):
        c = APIClient()
        c.force_authenticate(self.dev)
        url = f'/api/v1/organizations/{self.org.pk}/'
        r = c.patch(url, {'license_number': 'ORN-12'}, format='json')
        self.assertEqual(r.status_code, 400, r.data)
        r = c.patch(url, {'license_number': ' 12345 '}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.org.refresh_from_db()
        self.assertEqual(self.org.license_number, '12345')
