"""FBG-045 / 057 / 022 / 008 / 055 / 058 / 034 / 061 — CRM gaps closed in backend session 46."""
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.leads.models import Appointment, LeadActivity
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_lead, make_membership, make_org, make_user
from tests.test_runtime import LOCMEM

LEADS = '/api/v1/leads/'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=LOCMEM)
class CrmGapTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.agent_user, self.agent = make_agent(org=self.org, is_active=True)
        self.client_user = make_user(name='Sara Khan')
        self.lead = make_lead(self.client_user, self.org, assigned_agent=self.agent)

    def test_notes_timeline_and_patch_activity(self):
        c = api(self.owner, self.org)
        r = c.post(f'{LEADS}{self.lead.pk}/activities/', {'notes': 'Called, wants DHA'}, format='json')
        self.assertEqual((r.status_code, r.json()['action']), (201, 'note'), r.content)
        self.assertEqual(c.post(f'{LEADS}{self.lead.pk}/activities/', {'notes': ''}, format='json').status_code, 400)
        r = c.patch(f'{LEADS}{self.lead.pk}/', {'status': 'warm'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        row = LeadActivity.objects.get(lead=self.lead, action='status')
        self.assertEqual(row.meta, {'old_status': 'new', 'new_status': 'warm'})
        self.assertEqual(row.actor, self.owner)
        timeline = c.get(f'{LEADS}{self.lead.pk}/activities/').json()
        self.assertEqual({a['action'] for a in timeline}, {'note', 'status'})

    def test_org_activity_feed_is_scoped(self):
        other_owner, other = make_developer(org=make_org(name='Other'))
        foreign = make_lead(make_user(), other)
        LeadActivity.objects.create(lead=self.lead, actor=self.owner, action='note', notes='mine')
        LeadActivity.objects.create(lead=foreign, actor=other_owner, action='note', notes='theirs')
        body = api(self.owner, self.org).get(f'{LEADS}activities/?scope=org').json()
        self.assertEqual([r['notes'] for r in body['results']], ['mine'])
        self.assertEqual(body['results'][0]['lead_id'], str(self.lead.pk))
        self.assertEqual(body['results'][0]['lead_name'], 'Sara Khan')
        self.assertEqual(api(self.owner, self.org).get(f'{LEADS}activities/?before=x').status_code, 400)

    def test_calendar_range_agent_and_upcoming(self):
        now = timezone.now()
        a1 = Appointment.objects.create(lead=self.lead, agent=self.agent, scheduled_at=now + timedelta(days=1),
                                        status='rescheduled')
        Appointment.objects.create(lead=self.lead, agent=self.agent, scheduled_at=now + timedelta(days=10))
        c = api(self.owner, self.org)
        url = f'{LEADS}appointments/'
        start, end = (now.date()).isoformat(), (now + timedelta(days=3)).date().isoformat()
        ids = [r['id'] for r in c.get(url, {'start': start, 'end': end}).json()['results']]
        self.assertEqual(ids, [str(a1.pk)])
        up = c.get(url, {'upcoming': 'true'}).json()['results']
        self.assertEqual(up[0]['id'], str(a1.pk))                              # rescheduled counts
        self.assertEqual(len(c.get(url, {'agent': self.agent.pk}).json()['results']), 2)
        self.assertEqual(c.get(url, {'start': 'nope'}).status_code, 400)
        ics = api(self.agent_user, self.org).get(f'{url}{a1.pk}/calendar.ics/')
        self.assertEqual(ics.status_code, 200)
        self.assertIn(b'BEGIN:VCALENDAR', ics.content)

    def test_board_offset_and_filters(self):
        for i in range(3):
            make_lead(make_user(name=f'Ali {i}'), self.org)
        c = api(self.owner, self.org)
        first = c.get('/api/v1/leads/pipeline/board/', {'per_stage': 2}).json()['stages'][0]
        self.assertEqual((first['count'], len(first['leads']), first['has_more']), (4, 2, True))
        more = c.get('/api/v1/leads/pipeline/board/', {'per_stage': 2, 'offset': 2, 'stage': first['id']}).json()
        self.assertEqual(len(more['stages']), 1)
        self.assertEqual((len(more['stages'][0]['leads']), more['stages'][0]['has_more']), (2, False))
        q = c.get('/api/v1/leads/pipeline/board/', {'q': 'Sara'}).json()['stages'][0]
        self.assertEqual([l['name'] for l in q['leads']], ['Sara Khan'])
        mine = c.get('/api/v1/leads/pipeline/board/', {'agent': self.agent.pk}).json()['stages'][0]
        self.assertEqual(len(mine['leads']), 1)

    def test_manager_sets_agent_hours(self):
        manager = make_user()
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        body = {'rules': [{'weekday': 1, 'start': '10:00', 'end': '14:00'}], 'exceptions': []}
        r = api(manager, self.org).put(f'/api/v1/availability/?agent={self.agent.pk}', body, format='json')
        self.assertEqual((r.status_code, len(r.json()['rules'])), (200, 1), r.content)
        self.assertEqual(self.agent.availability_rules.count(), 1)
        crm = make_user()
        make_membership(crm, self.org, role=M.Role.CRM_OPERATOR)
        self.assertEqual(api(crm, self.org).get(f'/api/v1/availability/?agent={self.agent.pk}').status_code, 403)
        _, outsider = make_agent(org=make_org(name='Far'))
        self.assertEqual(api(manager, self.org).get(f'/api/v1/availability/?agent={outsider.pk}').status_code, 404)

    def test_manager_edits_routing_profile(self):
        url = f'/api/v1/leads/assignment/team/{self.agent.pk}/'
        r = api(self.owner, self.org).patch(url, {'cities': ['Lahore', 'lahore', ' Karachi '],
                                                  'specializations': ['plots']}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['cities'], r.json()['specializations']), (['Lahore', 'Karachi'], ['plots']))
        bad = api(self.owner, self.org).patch(url, {'specializations': ['yachts']}, format='json')
        self.assertEqual(bad.status_code, 400)
        from apps.core.models import AuditEvent
        self.assertTrue(AuditEvent.objects.filter(action='assignment.agent_profile_changed').exists())
