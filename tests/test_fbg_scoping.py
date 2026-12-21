"""FBG-002 / 009 / 015 / 037 / 049 — membership-first scoping, lead filters, reports, roster."""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.leads.models import ConversationMessage as CM
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_client, make_developer, make_lead, make_membership, make_org, make_property, make_user
from tests.test_runtime import LOCMEM

LEADS = '/api/v1/leads/'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def ids(resp):
    body = resp.json()
    rows = body['results'] if isinstance(body, dict) else body
    return {r['id'] for r in rows}


@override_settings(CACHES=LOCMEM)
class LeadScopeTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.other_owner, self.other = make_developer(org=make_org(name='Other'))
        self.agent_user, self.agent = make_agent(org=self.org, is_active=True)
        self.mine = make_lead(make_client(), self.org, assigned_agent=self.agent)
        self.theirs = make_lead(make_client(), self.org)
        self.foreign = make_lead(make_client(), self.other)

    def test_staff_roles_on_any_account_see_the_org(self):
        for role, account in (('team_manager', 'agent'), ('sales_manager', 'client'), ('crm_operator', 'client')):
            u = make_user(role=account)
            make_membership(u, self.org, role=role)
            self.assertEqual(ids(api(u, self.org).get(LEADS)), {str(self.mine.pk), str(self.theirs.pk)}, role)
        # a CRM operator on a client account also gets the org without the header
        crm = make_user()
        make_membership(crm, self.org, role=M.Role.CRM_OPERATOR)
        self.assertEqual(len(ids(api(crm).get(LEADS))), 2)

    def test_agent_sees_assigned_and_viewer_aggregates_only(self):
        self.assertEqual(ids(api(self.agent_user, self.org).get(LEADS)), {str(self.mine.pk)})
        viewer = make_user()
        make_membership(viewer, self.org, role=M.Role.VIEWER)
        self.assertEqual(ids(api(viewer, self.org).get(LEADS)), set())
        self.assertEqual(api(viewer, self.org).get(f'{LEADS}{self.mine.pk}/').status_code, 404)
        stats = api(viewer, self.org).get(f'{LEADS}stats/').json()
        self.assertEqual(stats['unassigned'], 1)

    def test_header_for_another_org_sees_nothing_and_legacy_still_works(self):
        r = api(self.owner, self.other).get(LEADS)                     # not a member there
        self.assertTrue(r.status_code == 403 or ids(r) == set(), r.status_code)
        self.assertEqual(len(ids(api(self.owner).get(LEADS))), 2)       # legacy developer rule

    def test_staff_assign_and_contacts(self):
        tm = make_user(role='agent')
        make_membership(tm, self.org, role=M.Role.TEAM_MANAGER)
        r = api(tm, self.org).post(f'{LEADS}{self.theirs.pk}/assign/', {'agent_id': self.agent.pk}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        crm = make_user()
        make_membership(crm, self.org, role=M.Role.CRM_OPERATOR)
        self.assertEqual(api(crm, self.org).get(f'{LEADS}contacts/').json()['count'], 2)
        viewer = make_user()
        make_membership(viewer, self.org, role=M.Role.VIEWER)
        self.assertEqual(api(viewer, self.org).post(f'{LEADS}{self.theirs.pk}/assign/',
                                                    {'agent_id': self.agent.pk}, format='json').status_code, 403)


@override_settings(CACHES=LOCMEM)
class LeadFilterTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.agent_user, self.agent = make_agent(org=self.org)
        self.c = api(self.owner, self.org)
        self.ali = make_lead(make_client(name='Ali Khan', phone='+923331112222'), self.org, score=80,
                             assigned_agent=self.agent, source='whatsapp')
        self.sara = make_lead(make_client(name='Sara', phone='+923339998888'), self.org, score=20, source='web')
        CM.objects.create(lead=self.ali, direction='inbound', channel='whatsapp', body='Is it still available?')

    def test_filters(self):
        self.assertEqual(ids(self.c.get(LEADS, {'score_min': 50})), {str(self.ali.pk)})
        self.assertEqual(ids(self.c.get(LEADS, {'assigned_agent': 'none'})), {str(self.sara.pk)})
        self.assertEqual(ids(self.c.get(LEADS, {'assigned_agent': self.agent.pk})), {str(self.ali.pk)})
        self.assertEqual(ids(self.c.get(LEADS, {'source': 'web'})), {str(self.sara.pk)})
        self.assertEqual(ids(self.c.get(LEADS, {'q': 'ali'})), {str(self.ali.pk)})
        self.assertEqual(ids(self.c.get(LEADS, {'q': '0333999'})), set())             # needs the country code
        self.assertEqual(ids(self.c.get(LEADS, {'q': '92333999'})), {str(self.sara.pk)})
        self.assertEqual(ids(self.c.get(LEADS, {'needs_reply': 'true'})), {str(self.ali.pk)})
        for bad in ({'score_min': 'x'}, {'status': 'nope'}, {'created_after': 'yesterday'}, {'ordering': 'name'}):
            self.assertEqual(self.c.get(LEADS, bad).status_code, 400, bad)

    def test_row_fields_ordering_and_cursor(self):
        rows = self.c.get(LEADS, {'ordering': '-last_activity_at'}).json()['results']
        self.assertEqual(rows[0]['id'], str(self.ali.pk))
        self.assertEqual(rows[0]['last_message_preview'], 'Is it still available?')
        self.assertTrue(rows[0]['needs_reply'])
        page = self.c.get(LEADS, {'paginate': 'cursor', 'limit': 1}).json()
        self.assertEqual(len(page['results']), 1)
        self.assertTrue(page['next'])
        nxt = self.c.get(page['next']).json()
        self.assertEqual(len(nxt['results']), 1)
        self.assertNotEqual(nxt['results'][0]['id'], page['results'][0]['id'])


@override_settings(CACHES=LOCMEM)
class ReportScopeTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        _, self.other = make_developer(org=make_org(name='Other'))
        make_lead(make_client(), self.org)
        make_lead(make_client(), self.other)
        make_lead(make_client(), self.other)

    def test_org_admin_on_agent_account_sees_only_their_org(self):
        """Was a leak: only developer accounts were filtered."""
        oa = make_user(role='agent')
        make_membership(oa, self.org, role=M.Role.ORG_ADMIN)
        self.assertEqual(api(oa, self.org).get('/api/v1/reports/leads/').json()['total'], 1)

    def test_viewer_and_manager_read_reports_and_dashboard(self):
        viewer = make_user()
        make_membership(viewer, self.org, role=M.Role.VIEWER)
        c = api(viewer, self.org)
        self.assertEqual(c.get('/api/v1/reports/leads/').json()['total'], 1)
        self.assertEqual(c.get('/api/v1/organizations/me/dashboard/').json()['leads']['total'], 1)
        stats = c.get('/api/v1/organizations/me/ai-stats/')
        self.assertEqual((stats.status_code, stats.json()['recent_conversations']), (200, []))
        agent_user, _ = make_agent(org=self.org)
        self.assertEqual(api(agent_user, self.org).get('/api/v1/reports/leads/').status_code, 403)
        self.assertEqual(api(agent_user, self.org).get('/api/v1/organizations/me/dashboard/').status_code, 403)
        crm = make_user()
        make_membership(crm, self.org, role=M.Role.CRM_OPERATOR)
        self.assertEqual(api(crm, self.org).get('/api/v1/organizations/me/dashboard/').status_code, 200)

    def test_org_list_shows_every_membership_and_roster_for_staff(self):
        tm = make_user()
        make_membership(tm, self.org, role=M.Role.TEAM_MANAGER)
        body = api(tm).get('/api/v1/organizations/').json()
        self.assertEqual([o['name'] for o in body['results']], ['Prime'])
        roster = api(tm, self.org).get('/api/v1/organizations/me/members/')
        self.assertEqual(roster.status_code, 200)
        self.assertTrue(all(m['user_phone'] is None for m in roster.json()))
        self.assertTrue(any(m['user_phone'] for m in api(self.owner, self.org).get(
            '/api/v1/organizations/me/members/').json()))
        agent_user, _ = make_agent(org=self.org)
        self.assertEqual(api(agent_user, self.org).get('/api/v1/organizations/me/members/').status_code, 403)
        self.assertEqual(api(tm, self.org).post('/api/v1/organizations/me/members/', {'phone': '+923000000001'},
                                                format='json').status_code, 403)


@override_settings(CACHES=LOCMEM)
class ListingScopeTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        _, self.other = make_developer(org=make_org(name='Other'))
        self.agent_user, self.agent = make_agent(org=self.org)
        self.live = make_property(org=self.org, status='published', listed_by_agent=self.agent)
        self.draft = make_property(org=self.org, status='draft')
        self.foreign = make_property(org=self.other, status='published')

    def test_route_org_scopes_list_for_every_member(self):
        tm = make_user()
        make_membership(tm, self.org, role=M.Role.TEAM_MANAGER)
        got = ids(api(tm, self.org).get('/api/v1/properties/', {'status': 'published,draft'}))
        self.assertEqual(got, {str(self.live.pk), str(self.draft.pk)})
        got = ids(api(self.agent_user, self.org).get('/api/v1/properties/', {'status': 'published,draft'}))
        self.assertEqual(got, {str(self.live.pk)})
        self.assertEqual(ids(api(self.owner, self.org).get('/api/v1/properties/', {'agent': self.agent.pk})),
                         {str(self.live.pk)})
        row = api(self.owner, self.org).get('/api/v1/properties/').json()['results'][0]
        self.assertEqual((row['is_own'], row['organization_id'], row['listing_agent']['id']),
                         (True, str(self.org.pk), self.agent.pk))

    def test_detail_permissions_and_create_response(self):
        d = api(self.owner, self.org).get(f'/api/v1/properties/{self.live.pk}/').json()
        self.assertTrue(d['can_manage'])
        self.assertIn('archived', d['allowed_transitions'])
        self.assertTrue(d['permissions']['can_edit'])
        viewer = make_user()
        make_membership(viewer, self.org, role=M.Role.VIEWER)
        d = api(viewer, self.org).get(f'/api/v1/properties/{self.live.pk}/').json()
        self.assertEqual((d['can_manage'], d['allowed_transitions']), (False, []))
        r = api(self.owner, self.org).post('/api/v1/properties/', {
            'title': 'New flat', 'city': 'Lahore', 'location': 'DHA', 'price': 100, 'category': 'residential',
            'size_value': 5, 'size_unit': 'marla', 'status': 'draft'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.json()['id'] and r.json()['ref_no'])
        self.assertEqual(r.json()['status'], 'draft')

    def test_admin_create_needs_an_owner(self):
        admin = make_user(role='admin', platform_role='ops_admin')
        body = {'title': 'Staff listing', 'city': 'Lahore', 'location': 'DHA', 'price': 100,
                'category': 'residential', 'size_value': 5, 'size_unit': 'marla', 'status': 'draft'}
        self.assertEqual(api(admin).post('/api/v1/properties/', body, format='json').status_code, 400)
        r = api(admin).post('/api/v1/properties/', {**body, 'organization': str(self.org.pk)}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['organization_id'], str(self.org.pk))
        r = api(admin).post('/api/v1/properties/', {**body, 'listing_owner_type': 'platform'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)

    def test_verification_once_and_readable(self):
        url = f'/api/v1/properties/{self.live.pk}/request_verification/'
        first = api(self.owner, self.org).post(url)
        self.assertEqual(first.status_code, 201)
        again = api(self.owner, self.org).post(url)
        self.assertEqual((again.status_code, again.json()['verification_id']), (200, first.json()['verification_id']))
        self.live.refresh_from_db()
        self.assertEqual(self.live.legal_status, 'pending')
        rows = api(self.owner, self.org).get(f'/api/v1/properties/{self.live.pk}/verifications/').json()
        self.assertEqual([r['status'] for r in rows], ['pending'])

    def test_bulk_transition_and_expiring_filter(self):
        from datetime import timedelta
        from django.utils import timezone
        type(self.live).objects.filter(pk=self.live.pk).update(expires_at=timezone.now() + timedelta(days=3))
        soon = (timezone.now() + timedelta(days=7)).date().isoformat()
        self.assertEqual(ids(api(self.owner, self.org).get('/api/v1/properties/', {'expires_before': soon})),
                         {str(self.live.pk)})
        r = api(self.owner, self.org).post('/api/v1/properties/bulk-transition/', {
            'ids': [str(self.live.pk), str(self.foreign.pk)], 'to': 'archived'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['succeeded'], r.json()['failed']), (1, 1))
        self.assertEqual(r.json()['results'][1]['code'], 'not_found')
