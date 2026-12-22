"""QA-BE-061: what a person who left an organization still sees, and what happens to their work there."""
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.leads.models import Appointment, Lead, LeadTask
from apps.organizations.membership import change_role, remove_member
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_client, make_developer, make_property

R = Lead.RoutingState


def _ids(answer):
    data = answer.json()
    return {row['id'] for row in (data['results'] if isinstance(data, dict) and 'results' in data else data)}


class FormerMemberTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer(org_name='Agency')
        self.user, self.agent = make_agent(org=self.org, name='Bilal', is_active=True)
        self.membership = M.objects.get(user=self.user, organization=self.org)
        self.client_user = make_client(name='Sana')
        self.lead = Lead.objects.create(user=self.client_user, organization=self.org, assigned_agent=self.agent,
                                        routing_state=R.AGENT_ASSIGNED)
        self.visit = Appointment.objects.create(lead=self.lead, agent=self.agent,
                                                scheduled_at=timezone.now() + timedelta(days=2))
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def _fresh(self):
        """Every request loads the person again."""
        self.api.force_authenticate(type(self.user).objects.get(pk=self.user.pk))

    def _leads(self, **headers):
        self._fresh()
        answer = self.api.get('/api/v1/leads/', **headers)
        self.assertEqual(answer.status_code, 200, answer.content[:200])
        return _ids(answer)

    def _visits(self):
        self._fresh()
        answer = self.api.get('/api/v1/leads/appointments/')
        self.assertEqual(answer.status_code, 200, answer.content[:200])
        return _ids(answer)

    def test_member_sees_own_leads_and_visits(self):
        """Control: without the header an agent's own leads and visits stay visible."""
        self.assertEqual(self._leads(), {str(self.lead.pk)})
        self.assertEqual(self._visits(), {str(self.visit.pk)})

    def test_removed_agent_no_longer_reads_the_leads(self):
        closed = Lead.objects.create(user=make_client(), organization=self.org, assigned_agent=self.agent,
                                     routing_state=R.CLOSED)
        remove_member(self.membership, actor=self.owner)
        self.assertEqual(self._leads(), set())
        self.assertEqual(self.api.get(f'/api/v1/leads/{self.lead.pk}/').status_code, 404)
        self.assertEqual(self.api.get(f'/api/v1/leads/{closed.pk}/').status_code, 404)
        self.assertEqual(self._visits(), set())

    def test_moved_agent_no_longer_reads_the_old_agencys_leads(self):
        _, other = make_developer(org_name='Other')
        self.agent.organization = other
        self.agent.save()
        self.assertEqual(self._leads(), set())
        self.assertEqual(self._visits(), set())

    def test_scope_alone_keeps_a_former_member_out(self):
        """A lead still pointing at them (older data, a closed lead) is not theirs to read."""
        remove_member(self.membership, actor=self.owner)
        Lead.objects.filter(pk=self.lead.pk).update(assigned_agent=self.agent)
        Appointment.objects.filter(pk=self.visit.pk).update(agent=self.agent)
        self.assertEqual(self._leads(), set())
        self.assertEqual(self._visits(), set())

    def test_open_work_goes_back_to_the_team(self):
        task = LeadTask.objects.create(lead=self.lead, organization=self.org, assignee=self.agent, title='Call',
                                       due_at=timezone.now() + timedelta(days=1),
                                       remind_at=timezone.now() + timedelta(hours=20))
        won = Lead.objects.create(user=make_client(), organization=self.org, assigned_agent=self.agent,
                                  routing_state=R.CLOSED)
        past = Appointment.objects.create(lead=self.lead, agent=self.agent, status='completed',
                                          scheduled_at=timezone.now() - timedelta(days=2))
        remove_member(self.membership, actor=self.owner)
        for row in (self.lead, task, won, past, self.visit):
            row.refresh_from_db()
        self.assertIsNone(self.lead.assigned_agent_id)
        self.assertEqual(self.lead.routing_state, R.ORG_QUEUE)
        self.assertIsNone(task.assignee_id)
        self.assertIsNone(self.visit.agent_id)
        self.assertEqual(self.visit.status, 'scheduled')             # the client's visit stands
        self.assertEqual(won.assigned_agent_id, self.agent.pk)       # history and figures stay
        self.assertEqual(past.agent_id, self.agent.pk)
        self.assertTrue(self.lead.activities.filter(meta__old_agent_id=self.agent.pk, meta__new_agent_id=None).exists())
        note = self.owner.notifications.filter(event='team.member_left').first()
        self.assertIsNotNone(note)
        self.assertIn('Bilal', note.message)

    def test_work_in_another_organization_stays(self):
        _, other = make_developer(org_name='Other')
        elsewhere = Lead.objects.create(user=make_client(), organization=other, assigned_agent=self.agent)
        remove_member(self.membership, actor=self.owner)
        elsewhere.refresh_from_db()
        self.assertEqual(elsewhere.assigned_agent_id, self.agent.pk)

    def test_viewer_gives_up_their_leads(self):
        change_role(self.owner, self.membership, 'viewer')
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.assigned_agent_id)

    def test_client_can_book_again(self):
        """The client of a former agent found no viewing times at all: only that agent was offered."""
        from datetime import time

        from apps.viewings.models import AvailabilityRule
        from apps.viewings.services import candidates
        _, colleague = make_agent(org=self.org, name='Hina', is_active=True)
        AvailabilityRule.objects.create(agent=colleague, weekday=0, start=time(9), end=time(17), timezone='UTC')
        listing = make_property(org=self.org)
        remove_member(self.membership, actor=self.owner)
        self.assertEqual(candidates(listing, self.client_user), [colleague.pk])

    def test_listing_no_longer_names_them(self):
        listing = make_property(org=self.org, assigned_agent=self.agent)
        remove_member(self.membership, actor=self.owner)
        listing.refresh_from_db()
        self.assertIsNone(listing.assigned_agent_id)

    def test_erased_agent_leaves_no_client_behind(self):
        from apps.compliance.erasure import RTBFOrchestrator
        from apps.compliance.models import DataDeletionRequest
        RTBFOrchestrator().execute(DataDeletionRequest.objects.create(user=self.user, regulation='LOCAL'))
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.assigned_agent_id)
        self.assertFalse(M.objects.filter(user=self.user).exists())
        note = self.owner.notifications.get(event='team.member_left')
        self.assertIn('An agent no longer works these: open leads 1', note.message)

    def _closed_and_left(self):
        Lead.objects.filter(pk=self.lead.pk).update(routing_state=R.CLOSED)
        remove_member(self.membership, actor=self.owner)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_agent_id, self.agent.pk)

    def test_reopened_lead_does_not_go_back_to_them(self):
        from apps.leads import pipeline
        self._closed_and_left()
        stages = pipeline.stages(self.org)
        lost = next(s for s in stages if s.kind == 'lost')
        first = next(s for s in stages if s.kind not in ('won', 'lost'))
        pipeline.move(self.lead, lost.pk, user=self.owner)
        lead = pipeline.move(self.lead, first.pk, user=self.owner)
        self.assertIsNone(lead.assigned_agent_id)
        self.assertEqual(lead.routing_state, R.ORG_QUEUE)

    def test_returning_client_goes_to_the_team(self):
        from apps.enquiries import services as E
        self._closed_and_left()
        E.create(self.client_user, message='Still available?', listing=make_property(org=self.org))
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.assigned_agent_id)
        self.assertEqual(self.lead.routing_state, R.ORG_QUEUE)

    def test_hot_lead_alert_never_reaches_a_former_member(self):
        self._closed_and_left()
        with patch('apps.notifications.delivery.enqueue_whatsapp_text') as send:
            self.lead.score = 95
            self.lead.save()
        send.assert_not_called()

    def test_reopened_lead_stays_with_a_current_agent(self):
        """Control."""
        from apps.leads.assignment import working_agent
        self.assertEqual(working_agent(self.lead), self.agent)
        with patch('apps.notifications.delivery.enqueue_whatsapp_text') as send:
            self.lead.score = 95
            self.lead.save()
        send.assert_called_once()

    def test_confirm_does_not_undo_a_cancellation(self):
        """QA-BE-065: the client cancels while the agent's "confirm" is on its way."""
        from apps.leads.views import AppointmentViewSet
        real = AppointmentViewSet.get_object

        def cancelled_meanwhile(view):
            appt = real(view)
            Appointment.objects.filter(pk=appt.pk).update(status='cancelled')
            return appt
        self._fresh()
        with patch.object(AppointmentViewSet, 'get_object', cancelled_meanwhile):
            answer = self.api.post(f'/api/v1/leads/appointments/{self.visit.pk}/confirm/')
        self.assertEqual(answer.status_code, 400)
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.status, 'cancelled')
