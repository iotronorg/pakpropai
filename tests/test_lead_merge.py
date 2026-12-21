"""
FBG-134: lead duplicates and merge — who may, within one organization only, audited.
FBG-162: everything on the merged lead ends up on the kept one.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import AuditEvent
from apps.leads.merge import MOVED
from apps.leads.models import Lead, LeadActivity, LeadListing, LeadOffer, LeadScoreHistory, LeadTask
from tests.factories import make_client, make_lead, make_org, make_property, make_user


def admin(platform_role=None):
    return make_user(role='admin', platform_role=platform_role, is_staff=True)


class LeadMergeBase(TestCase):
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


class LeadMergeTest(LeadMergeBase):
    def test_ops_admin_merges_within_one_organization_and_it_is_audited(self):
        r = self.merge(admin('ops_admin'), self.keep, self.dup)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Lead.objects.filter(pk=self.dup.pk).exists())
        self.keep.refresh_from_db()
        self.assertEqual(self.keep.score, 70)
        e = AuditEvent.objects.get(action='lead.merged')
        self.assertEqual((e.target_id, e.organization_id, e.meta['secondary_id']), (str(self.keep.pk), str(self.org.pk), str(self.dup.pk)))

    def test_super_admins_may_merge_role_less_admins_may_not(self):
        # SEC-ADM-001: an admin account with no platform role is no longer a legacy full admin.
        other = make_lead(self.person, self.org)
        self.assertEqual(self.merge(admin(None), self.keep, other).status_code, 403)
        self.assertEqual(self.merge(admin('super_admin'), self.keep, self.dup).status_code, 200)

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


class MergeKeepsTheWorkTest(LeadMergeBase):
    """FBG-162."""

    def offer(self, lead, prop=None, status='open', amount=100):
        return LeadOffer.objects.create(lead=lead, organization=self.org, property=prop, amount=amount,
                                        currency='PKR', status=status)

    def merged(self):
        r = self.merge(admin('ops_admin'), self.keep, self.dup)
        self.assertEqual(r.status_code, 200, r.data)
        return r, AuditEvent.objects.get(action='lead.merged').meta

    def test_every_relation_to_a_lead_is_moved(self):
        relations = {f.get_accessor_name() for f in Lead._meta.get_fields() if f.auto_created and not f.concrete}
        self.assertEqual(relations, set(MOVED), 'a new relation to Lead must be moved in apps/leads/merge.py')

    def test_tasks_offers_notes_history_and_kept_listings_move(self):
        due = timezone.now() + timedelta(days=1)
        listing = make_property(organization=self.org)
        rows = [
            LeadTask.objects.create(lead=self.dup, organization=self.org, title='Call', due_at=due, remind_at=due),
            self.offer(self.dup, listing),
            LeadActivity.objects.create(lead=self.dup, action='note', notes='Wants a garden'),
            LeadScoreHistory.objects.create(lead=self.dup, old_score=1, new_score=2),
            LeadListing.objects.create(lead=self.dup, property=listing),
        ]
        r, meta = self.merged()
        for row in rows:
            row.refresh_from_db()
            self.assertEqual(row.lead_id, self.keep.pk, type(row).__name__)
        for name in ('tasks', 'offers', 'saved_listings'):
            self.assertEqual((meta[name], r.data['transferred'][name]), (1, 1), name)
        self.assertGreaterEqual(meta['activities'], 1)

    def test_a_listing_kept_on_both_stays_once_with_its_note(self):
        both, only = make_property(organization=self.org), make_property(organization=self.org)
        mine = LeadListing.objects.create(lead=self.keep, property=both)
        LeadListing.objects.create(lead=self.dup, property=both, note='Corner plot')
        LeadListing.objects.create(lead=self.dup, property=only)
        _, meta = self.merged()
        self.assertEqual(set(self.keep.saved_listings.values_list('property_id', flat=True)), {both.pk, only.pk})
        mine.refresh_from_db()
        self.assertEqual((mine.note, meta['saved_listings']), ('Corner plot', 1))

    def test_accepted_offers_on_the_same_listing(self):
        same, another = make_property(organization=self.org), make_property(organization=self.org)
        mine = self.offer(self.keep, same, 'accepted')
        clash, free = self.offer(self.dup, same, 'accepted', 90), self.offer(self.dup, another, 'accepted')
        _, meta = self.merged()
        for o in (mine, clash, free):
            o.refresh_from_db()
            self.assertEqual(o.lead_id, self.keep.pk)
        self.assertEqual((mine.status, clash.status, free.status), ('accepted', 'withdrawn', 'accepted'))
        self.assertIn('merged', clash.decision_note)
        self.assertEqual((meta['offers'], meta['offers_withdrawn']), (2, 1))

    def test_campaign_sent_to_both_keeps_the_sent_row(self):
        from apps.campaigns.models import Campaign, CampaignRecipient, ReferralLink
        c = Campaign.objects.create(organization=self.org, name='Eid')
        CampaignRecipient.objects.create(campaign=c, lead=self.keep, phone='1')
        sent = CampaignRecipient.objects.create(campaign=c, lead=self.dup, phone='1', delivery_status='sent')
        ReferralLink.objects.create(org=self.org, lead=self.keep, code='a')
        ReferralLink.objects.create(org=self.org, lead=self.dup, code='b')
        self.merged()
        self.assertEqual(list(self.keep.campaign_recipients.values_list('pk', flat=True)), [sent.pk])
        self.assertEqual(ReferralLink.objects.get(code='a').lead_id, self.keep.pk)
        self.assertIsNone(ReferralLink.objects.get(code='b').lead_id)

    def test_commission_records_no_longer_stop_the_merge(self):
        from apps.marketplace.models import CommissionLedgerEntry, SyndicationLeadSubmission, SyndicationListing
        listing = SyndicationListing.objects.create(property=make_property(organization=self.org), developer_org=self.org,
                                                    commission_type='fixed', commission_value=10)
        sub = SyndicationLeadSubmission.objects.create(listing=listing, lead=self.dup)
        # PROTECTs the submission: the merge used to fail on it.
        CommissionLedgerEntry.objects.create(listing=listing, submission=sub, developer_org=self.org, broker_org=self.other,
                                             commission_amount=10, commission_type='fixed')
        self.merged()
        sub.refresh_from_db()
        self.assertEqual(sub.lead_id, self.keep.pk)
