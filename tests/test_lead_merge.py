"""
FBG-134: lead duplicates and merge — who may, within one organization only, audited.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.models import AuditEvent
from apps.leads.models import Lead
from tests.factories import make_client, make_lead, make_org, make_user


def admin(platform_role=None):
    return make_user(role='admin', platform_role=platform_role, is_staff=True)


class LeadMergeTest(TestCase):
    def setUp(self):
        self.org, self.other = make_org('One'), make_org('Two')
        self.person = make_client()
        self.keep = make_lead(self.person, self.org, notes='first', score=40)
        self.dup = make_lead(self.person, self.org, notes='second', score=70)
        self.foreign = make_lead(self.person, self.other)

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def merge(self, user, primary, secondary):
        return self.api(user).post('/api/v1/leads/merge/', {'primary_id': str(primary.pk), 'secondary_id': str(secondary.pk)},
                                   format='json')

    def test_ops_admin_merges_within_one_organization_and_it_is_audited(self):
        r = self.merge(admin('ops_admin'), self.keep, self.dup)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Lead.objects.filter(pk=self.dup.pk).exists())
        self.keep.refresh_from_db()
        self.assertEqual(self.keep.score, 70)
        e = AuditEvent.objects.get(action='lead.merged')
        self.assertEqual((e.target_id, e.organization_id, e.meta['secondary_id']), (str(self.keep.pk), str(self.org.pk), str(self.dup.pk)))

    def test_super_and_legacy_admins_may_merge(self):
        self.assertEqual(self.merge(admin('super_admin'), self.keep, self.dup).status_code, 200)
        other = make_lead(self.person, self.org)
        self.assertEqual(self.merge(admin(None), self.keep, other).status_code, 200)

    def test_other_platform_roles_are_refused(self):
        for role in ('support_admin', 'billing_admin', 'compliance_admin', 'ai_admin'):
            self.assertEqual(self.merge(admin(role), self.keep, self.dup).status_code, 403, role)
        self.assertEqual(self.merge(make_user(role='developer'), self.keep, self.dup).status_code, 403)
        self.assertTrue(Lead.objects.filter(pk=self.dup.pk).exists())
        self.assertFalse(AuditEvent.objects.filter(action='lead.merged').exists())

    def test_leads_of_different_organizations_are_refused(self):
        r = self.merge(admin('ops_admin'), self.keep, self.foreign)
        self.assertEqual((r.status_code, r.data['error_info']['code']), (409, 'lead.merge_other_org'))
        self.assertTrue(Lead.objects.filter(pk=self.foreign.pk).exists())
        nobody = make_lead(make_client(), None)
        self.assertEqual(self.merge(admin('ops_admin'), nobody, self.keep).status_code, 409)

    def test_leads_without_an_organization_may_merge(self):
        p = make_client()
        a, b = make_lead(p, None), make_lead(p, None)
        self.assertEqual(self.merge(admin('ops_admin'), a, b).status_code, 200)

    def test_bad_ids(self):
        ops = admin('ops_admin')
        r = self.api(ops).post('/api/v1/leads/merge/', {'primary_id': 'nope', 'secondary_id': str(self.dup.pk)}, format='json')
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.merge(ops, self.keep, self.keep).status_code, 400)

    def test_duplicates_carry_the_organization_and_follow_orgs_read(self):
        r = self.api(admin('support_admin')).get('/api/v1/leads/duplicates/')
        self.assertEqual(r.status_code, 200)
        orgs = {l['id']: l['organization_id'] for g in r.data['results'] for l in g['leads']}
        self.assertEqual(orgs[str(self.keep.pk)], str(self.org.pk))
        self.assertEqual(orgs[str(self.foreign.pk)], str(self.other.pk))
        self.assertEqual(self.api(admin('ai_admin')).get('/api/v1/leads/duplicates/').status_code, 403)
