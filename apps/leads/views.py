import logging
import re

from django.db import transaction
from django.db.models import Avg, BooleanField, Case, Q, When
from django.utils import timezone
from rest_framework import exceptions, viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema

from apps.core.idempotency import IDEMPOTENCY_PARAMETER, idempotent
from apps.core.permissions import get_user_org
from apps.core.scope import ChatDataAccess
from apps.viewings.views import FeedbackSerializer, ViewingRefused, save_feedback
from .manual import ManualLeadSerializer, person_name
from .models import Lead, LeadActivity, LeadScoreHistory, Appointment, ConversationMessage
from .serializers import (AppointmentSerializer, ConversationMessageSerializer, LeadNoteSerializer,
                          LeadSendListingSerializer, LeadSendMessageSerializer, LeadSendTemplateSerializer,
                          LeadSerializer, LeadActivitySerializer, LeadScoreHistorySerializer)

logger = logging.getLogger(__name__)


def _check_ai_consent(lead):
    """FBG-083: a person who switched AI processing off is not read by the AI here either."""
    from apps.compliance import consent
    from apps.core.errors import ApiError
    if not consent.allows(lead.user, consent.AI):
        raise ApiError('This person switched AI processing off.', 'ai.consent_off', 403)


def _lead_log(lead):
    """T-3100: summaries and suggested replies read the CRM log and the WhatsApp chat (text only)."""
    from .contacts import lead_messages
    return lead_messages(lead).exclude(body='')


class IsDashboardUser(permissions.BasePermission):
    """Legacy dashboard accounts, or any active membership role (FBG-002)."""
    def has_permission(self, request, view):
        from apps.core.scope import is_dashboard_user
        return is_dashboard_user(request.user)


class LeadAccess(IsDashboardUser):
    """KI-159: platform admins read leads by role. What was said in the lead's chat follows the inbox roles."""
    CHAT = ('messages', 'conversations', 'summarize', 'suggest_replies')

    def has_permission(self, request, view):
        from apps.core.scope import CHAT_ADMINS, LEAD_ADMINS, admin_may_call
        if not super().has_permission(request, view):
            return False
        if getattr(view, 'action', None) in self.CHAT:      # summarize and suggest-replies are POST but change nothing
            return admin_may_call(request, CHAT_ADMINS, write=CHAT_ADMINS)
        return admin_may_call(request, LEAD_ADMINS)


class LeadViewSet(viewsets.ModelViewSet):
    serializer_class   = LeadSerializer
    permission_classes = [LeadAccess]
    http_method_names  = ['get', 'post', 'patch', 'head', 'options']

    @extend_schema(parameters=[IDEMPOTENCY_PARAMETER], request=ManualLeadSerializer, responses={
        201: LeadSerializer, 400: OpenApiResponse(description='Invalid fields, or no organization'),
        403: OpenApiResponse(description='The role cannot add leads'),
        409: OpenApiResponse(description='`lead.duplicate`: an open lead exists; `lead_id` when you may open it')})
    @idempotent
    def create(self, request, *args, **kwargs):
        """Add a lead by hand: a walk-in or a phone call (FBG-065)."""
        from . import manual
        body = ManualLeadSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        lead = manual.create(request.user, body.validated_data)
        if isinstance(lead, manual.Duplicate):
            message = 'This person already has an open lead here.'
            return Response({'detail': message, 'lead_id': str(lead.lead_id) if lead.lead_id else None,
                             'error_info': {'status': 409, 'code': 'lead.duplicate', 'message': message}},
                            status=status.HTTP_409_CONFLICT)
        return Response(LeadSerializer(lead, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):     # schema generation (T-1091)
            return Lead.objects.none()
        from .scope import scoped_leads                    # FBG-002: membership first
        return self._filter(scoped_leads(self.request.user))

    def _filter(self, qs):
        """FBG-015: filters, search and ordering on the list (detail routes are only annotated)."""
        from . import list_filters
        if getattr(self, 'action', None) == 'list':
            return list_filters.apply(self.request, qs)
        return list_filters.annotate_activity(qs)

    @property
    def paginator(self):
        if not hasattr(self, '_paginator'):
            from . import list_filters
            if getattr(self, 'request', None) is not None and list_filters.wants_cursor(self.request):
                self._paginator = list_filters.LeadCursorPagination()
            else:
                self._paginator = super().paginator
        return self._paginator

    @extend_schema(parameters=[
        OpenApiParameter('stage', str, many=True, description='Stage ids (repeat or comma separated)'),
        OpenApiParameter('status', str), OpenApiParameter('intent', str), OpenApiParameter('source', str),
        OpenApiParameter('routing_state', str),
        OpenApiParameter('assigned_agent', str, description='Agent id, `me` or `none`'),
        OpenApiParameter('score_min', int), OpenApiParameter('score_max', int),
        OpenApiParameter('created_after', str), OpenApiParameter('created_before', str),
        OpenApiParameter('last_activity_after', str), OpenApiParameter('needs_reply', bool),
        OpenApiParameter('q', str, description='Name or phone prefix'),
        OpenApiParameter('ordering', str, enum=['-created_at', 'created_at', '-score', 'score',
                                                '-last_activity_at', 'last_activity_at', 'stage']),
        OpenApiParameter('cursor', str, description='Cursor paging (also `paginate=cursor`); `limit` ≤ 100'),
        OpenApiParameter('limit', int), OpenApiParameter('paginate', str, enum=['cursor']),
    ])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(detail=False, methods=['get'], url_path='stats')
    def stats(self, request):
        """GET /leads/stats/ — KPI summary scoped to caller's org/role (viewers: the organization's totals)."""
        from .scope import scope_leads
        qs = scope_leads(request.user, Lead.objects.all(), aggregates=True)
        # T-1050c: "today" is the active org's local day (was a UTC date vs PKT buckets)
        from apps.markets.services import local_day_bounds, user_timezone
        day_start, day_end = local_day_bounds(user_timezone(request.user))
        hot_leads   = qs.filter(score__gte=70).count()
        unassigned  = qs.filter(assigned_agent__isnull=True).count()
        avg_score   = qs.aggregate(v=Avg('score'))['v']
        new_today   = qs.filter(created_at__gte=day_start, created_at__lt=day_end).count()
        return Response({
            'hot_leads':  hot_leads,
            'unassigned': unassigned,
            'avg_score':  round(avg_score, 1) if avg_score is not None else None,
            'new_today':  new_today,
        })

    @extend_schema(request=None, responses=LeadSerializer)
    @action(detail=True, methods=['post'], url_path='move-stage')
    def move_stage(self, request, pk=None):
        """POST /leads/{id}/move-stage/ {stage, note?} — move the lead in its organization's pipeline (T-3030)."""
        from .pipeline_views import move_stage
        return move_stage(self, request, pk)

    @action(detail=True, methods=['get'], url_path='suggest-agents')
    def suggest_agents(self, request, pk=None):
        """GET /leads/{id}/suggest-agents/ — top 3 candidates under the organization's rules (T-3040).

        Each agent carries ``assignment``: strategy, matched rules, open leads and cap.
        """
        lead = self.get_object()
        from .services import suggest_agents_for_lead
        from apps.agents.serializers import AgentSerializer
        agents = suggest_agents_for_lead(lead, limit=3)
        rows = AgentSerializer(agents, many=True, context={'request': request}).data
        return Response([{**row, 'assignment': getattr(a, 'assignment', None)} for row, a in zip(rows, agents)])

    @action(detail=True, methods=['post'], url_path='assign')
    def assign(self, request, pk=None):
        """POST /leads/{id}/assign/ — assign one of the organization's agents to this lead."""
        from apps.core.scope import is_staff_member
        if not is_staff_member(request.user):                 # FBG-002: STAFF memberships assign
            return Response({'detail': 'Organization staff access required.'},
                            status=status.HTTP_403_FORBIDDEN)
        lead = self.get_object()
        agent_id = request.data.get('agent_id')
        if not agent_id:
            return Response({'detail': 'agent_id is required.'},
                            status=status.HTTP_400_BAD_REQUEST)
        from apps.agents.models import Agent
        from .assignment import org_agents
        # T-3040: an organization's lead goes to its own agents or its active freelance
        # collaborators (was: internal agents only); platform admins may pick any agent.
        if request.user.role == 'admin' and lead.organization_id is None:
            agents = Agent.objects.filter(is_active=True)
        elif lead.organization_id is None:
            agents = Agent.objects.none()
        else:
            agents = org_agents(lead.organization)
        agent = agents.filter(pk=agent_id).first() if str(agent_id).isdigit() else None
        if agent is None:
            return Response({'detail': 'Agent not found or inactive.'},
                            status=status.HTTP_404_NOT_FOUND)
        from .services import assign_agent_to_lead
        assign_agent_to_lead(lead, agent, actor=request.user)
        return Response(LeadSerializer(self.get_queryset().get(pk=lead.pk)).data)

    @action(detail=True, methods=['post'], url_path='auto-assign')
    def auto_assign(self, request, pk=None):
        """POST /leads/{id}/auto-assign/ — the organization's assignment rules pick the agent (T-3040)."""
        from apps.core.scope import is_staff_member
        if not is_staff_member(request.user):                 # FBG-002: STAFF memberships assign
            return Response({'detail': 'Organization staff access required.'},
                            status=status.HTTP_403_FORBIDDEN)
        lead = self.get_object()
        from .assignment import auto_assign
        if auto_assign(lead, actor=request.user, reassign=True) is None:
            return Response({'detail': 'No suitable agent found for this lead.'},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(LeadSerializer(self.get_queryset().get(pk=lead.pk)).data)

    @extend_schema(parameters=[OpenApiParameter('before', str), OpenApiParameter('limit', int)],
                   responses={200: OpenApiResponse(description='Messages newest first, with a `next` cursor')})
    @action(detail=True, methods=['get'], url_path='messages')
    def messages(self, request, pk=None):
        """GET /leads/{id}/messages/ — the lead's CRM log and WhatsApp chat in one list (T-3100)."""
        from .contact_views import messages_response
        from .contacts import lead_messages
        return messages_response(request, lead_messages(self.get_object()))

    @action(detail=True, methods=['get'], url_path='conversations')
    def conversations(self, request, pk=None):
        """GET /leads/{id}/conversations/ — the CRM log only. Deprecated: use ``messages/`` (T-3100)."""
        lead = self.get_object()
        msgs = lead.crm_messages().select_related('sender').order_by('created_at')
        serializer = ConversationMessageSerializer(msgs, many=True)
        return Response(serializer.data)

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx['with_conversation'] = getattr(self, 'action', None) == 'retrieve'       # FBG-016
        return ctx

    @extend_schema(request=LeadSendMessageSerializer, parameters=[OpenApiParameter(
        'Idempotency-Key', str, location=OpenApiParameter.HEADER, required=False)],
        responses={201: ConversationMessageSerializer, 200: ConversationMessageSerializer,
                   409: OpenApiResponse(description='whatsapp.window_closed / lead.contact_withheld'),
                   502: OpenApiResponse(description='whatsapp.send_failed: nothing was sent or recorded')})
    @action(detail=True, methods=['post'], url_path='send-message')
    def send_message(self, request, pk=None):
        """
        POST /leads/{id}/send-message/ {body, buttons?} — send a WhatsApp message now (FBG-060).
        Inside the 24 h window only (409 ``whatsapp.window_closed``); when WhatsApp refuses → 502
        ``whatsapp.send_failed`` and nothing is recorded. ``buttons`` (≤ 3 short labels) sends reply
        buttons (FBG-012). ``Idempotency-Key`` replays the first message (200).
        """
        from . import messaging
        lead = self.get_object()
        body = LeadSendMessageSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        msg, created = messaging.send_text(lead, request.user, body.validated_data['body'],
                                           key=messaging.idempotency_key(request),
                                           buttons=body.validated_data.get('buttons'))
        return Response(ConversationMessageSerializer(msg).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @extend_schema(request=LeadSendTemplateSerializer, parameters=[OpenApiParameter(
        'Idempotency-Key', str, location=OpenApiParameter.HEADER, required=True)],
        responses={201: OpenApiResponse(description='{message_id, status: queued}'),
                   400: OpenApiResponse(description='whatsapp.template_values (wrong number of values)'),
                   409: OpenApiResponse(description='whatsapp.template_not_approved / whatsapp.template_language / whatsapp.opted_out'),
                   429: OpenApiResponse(description='whatsapp.rate_limited')})
    @action(detail=True, methods=['post'], url_path='send-template')
    def send_template(self, request, pk=None):
        """POST /leads/{id}/send-template/ — re-open the conversation with an approved template (FBG-017)."""
        from . import messaging
        lead = self.get_object()
        body = LeadSendTemplateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        msg, created = messaging.queue_template(lead, request.user, name=d['template_name'],
                                                language=d.get('language') or '', variables=d.get('variables'),
                                                key=messaging.idempotency_key(request, required=True))
        return Response({'message_id': str(msg.pk), 'status': msg.delivery_status or 'queued'},
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @extend_schema(request=LeadSendListingSerializer, responses={201: OpenApiResponse(description='{message_id, status}'),
                                                             409: OpenApiResponse(description='whatsapp.window_closed')})
    @action(detail=True, methods=['post'], url_path='send-listing')
    def send_listing(self, request, pk=None):
        """
        POST /leads/{id}/send-listing/ {property_id, note?} — send a listing card (photo, title, price,
        place, link) into the person's WhatsApp (FBG-025); inside the window only.
        """
        from apps.properties.models import Property
        from . import messaging
        lead = self.get_object()
        body = LeadSendListingSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        prop = Property.objects.filter(pk=body.validated_data['property_id'], status__in=('published', 'under_offer')).first()
        if prop is None:
            raise exceptions.NotFound('Listing not found or not live.')
        msg, created = messaging.queue_listing(lead, request.user, prop, note=body.validated_data.get('note', ''),
                                               key=messaging.idempotency_key(request))
        return Response({'message_id': str(msg.pk), 'status': msg.delivery_status or 'queued'},
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @extend_schema(responses={200: OpenApiResponse(description='criteria, shortlist, recent results')})
    @action(detail=True, methods=['get'], url_path='client-context')
    def client_context(self, request, pk=None):
        """GET /leads/{id}/client-context/ — what the person was looking for with the AI (FBG-044)."""
        from .client_context import for_lead
        return Response(for_lead(self.get_object()))

    @action(detail=True, methods=['post'], url_path='summarize')
    def summarize(self, request, pk=None):
        """
        POST /leads/{id}/summarize/
        Returns an AI-written summary of the lead's conversation history.
        """
        lead = self.get_object()
        _check_ai_consent(lead)
        msgs = list(
            _lead_log(lead).order_by('-created_at')[:30]
        )[::-1]  # last 30 messages, oldest first

        if not msgs:
            return Response({'summary': 'No conversation history yet.'})

        transcript = '\n'.join(
            f"{'Client' if m.direction == 'inbound' else 'Agent'}: {m.body}"
            for m in msgs
        )
        # T-1120: registered prompt, market from the lead's org; the phone number
        # is no longer sent to the model (it added nothing to the summary).
        try:
            from apps.ai import llm
            summary = llm.complete('lead.summary', {
                'status': lead.status, 'budget_min': lead.budget_min or '?',
                'budget_max': lead.budget_max or '?', 'city': lead.city_interest or 'unknown',
                'count': len(msgs), 'transcript': transcript,
            }, country=getattr(lead.organization, 'country', None), organization=lead.organization,
                user=request.user,
                interaction_type='lead_summary', max_tokens=400, temperature=0.3).text
        except Exception as exc:
            logger.error(f"Summarize failed for lead {lead.id}: {exc}")
            return Response({'detail': 'AI summarization unavailable.'}, status=503)

        return Response({'summary': summary, 'message_count': len(msgs)})

    @action(detail=True, methods=['post'], url_path='suggest-replies')
    def suggest_replies(self, request, pk=None):
        """
        POST /leads/{id}/suggest-replies/
        Returns 3 context-aware reply suggestions for the agent.
        """
        lead = self.get_object()
        _check_ai_consent(lead)
        msgs = list(_lead_log(lead).order_by('-created_at')[:10])[::-1]

        if not msgs:
            return Response({'suggestions': []})

        last_inbound = next(
            (m.body for m in reversed(msgs) if m.direction == 'inbound'), None
        )
        if not last_inbound:
            return Response({'suggestions': []})

        recent = '\n'.join(
            f"{'Client' if m.direction == 'inbound' else 'Agent'}: {m.body}"
            for m in msgs[-6:]
        )
        try:
            from apps.ai import llm
            raw = llm.complete('lead.suggest_replies', {
                'status': lead.status, 'city': lead.city_interest or 'unknown',
                'budget_max': lead.budget_max or '?', 'recent': recent, 'last_inbound': last_inbound,
            }, country=getattr(lead.organization, 'country', None), organization=lead.organization,
                user=request.user,
                interaction_type='reply_suggest', max_tokens=300, temperature=0.6).text
            suggestions = llm.parse_json(raw)
            if not isinstance(suggestions, list):
                suggestions = []
            suggestions = [str(s) for s in suggestions[:3]]
        except Exception as exc:
            logger.error(f"suggest-replies failed for lead {lead.id}: {exc}")
            suggestions = []

        return Response({'suggestions': suggestions})

    def perform_update(self, serializer):
        """FBG-057: a manual status or notes change leaves a trace in the lead's activity."""
        lead = serializer.instance
        before = {'status': lead.status, 'notes': lead.notes}
        with transaction.atomic():
            lead = serializer.save()
            if lead.status != before['status']:
                LeadActivity.objects.create(lead=lead, actor=self.request.user, action=LeadActivity.ActionType.STATUS,
                                            meta={'old_status': before['status'], 'new_status': lead.status})
            if lead.notes != before['notes']:
                LeadActivity.objects.create(lead=lead, actor=self.request.user, action=LeadActivity.ActionType.NOTE,
                                            notes=lead.notes[:2000], meta={'field': 'notes', 'edited': True})

    @extend_schema(methods=['POST'], request=LeadNoteSerializer, responses={201: LeadActivitySerializer})
    @action(detail=True, methods=['get', 'post'], url_path='activities')
    def activities(self, request, pk=None):
        """
        GET /leads/{id}/activities/ — chronological activity log for this lead.
        POST {action: "note", notes} — append an internal note (FBG-045): append-only, audited, the
        author and time are recorded. Never sent to the person.
        """
        lead = self.get_object()
        if request.method == 'POST':
            body = LeadNoteSerializer(data=request.data)
            body.is_valid(raise_exception=True)
            from apps.core.models import AuditLog
            with transaction.atomic():
                row = LeadActivity.objects.create(lead=lead, actor=request.user, action=LeadActivity.ActionType.NOTE,
                                                  notes=body.validated_data['notes'], meta={'internal': True})
                AuditLog.log(actor=request.user, action=AuditLog.Action.CREATE, target=lead,
                             detail='Internal note added', request=request)
            return Response(LeadActivitySerializer(row).data, status=status.HTTP_201_CREATED)
        qs = LeadActivity.objects.filter(lead=lead).select_related('actor').order_by('-created_at')
        return Response(LeadActivitySerializer(qs, many=True).data)

    @extend_schema(parameters=[OpenApiParameter('scope', str, enum=['org']), OpenApiParameter('action', str),
                               OpenApiParameter('before', str, description='ISO time: older rows (paging)'),
                               OpenApiParameter('limit', int, description='1–100, default 50')],
                   responses=LeadActivitySerializer(many=True))
    @action(detail=False, methods=['get'], url_path='activities')
    def org_activities(self, request):
        """
        GET /leads/activities/?scope=org — recent activity on every lead the caller sees (FBG-022), newest
        first; ``before`` pages back. Each row adds ``lead_id`` and ``lead_name``.
        """
        from apps.core.query_params import int_param
        from django.utils.dateparse import parse_datetime
        from .scope import scoped_leads
        limit = int_param(request.query_params, 'limit', 50, min_value=1, max_value=100)
        qs = (LeadActivity.objects.filter(lead__in=scoped_leads(request.user).values('pk'))
              .select_related('actor', 'lead__user').order_by('-created_at'))
        if (kind := request.query_params.get('action')) in LeadActivity.ActionType.values:
            qs = qs.filter(action=kind)
        if (before := request.query_params.get('before')):
            from apps.core.dates import parse_datetime as safe_datetime
            when = safe_datetime(before)
            if when is None:
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'before': 'Use an ISO 8601 date-time.'})
            qs = qs.filter(created_at__lt=when)
        rows = list(qs[:limit])
        data = LeadActivitySerializer(rows, many=True).data
        for row, a in zip(data, rows):
            row['lead_id'] = str(a.lead_id)
            row['lead_name'] = person_name(a.lead)
        return Response({'results': data, 'next': rows[-1].created_at.isoformat() if len(rows) == limit else None})

    @action(detail=True, methods=['get'], url_path='score-history')
    def score_history(self, request, pk=None):
        """GET /leads/{id}/score-history/ — intent score change log for this lead."""
        lead = self.get_object()
        qs = LeadScoreHistory.objects.filter(lead=lead).select_related('changed_by').order_by('-created_at')
        return Response(LeadScoreHistorySerializer(qs, many=True).data)


class AppointmentViewSet(viewsets.ModelViewSet):
    serializer_class   = AppointmentSerializer
    permission_classes = [IsDashboardUser, ChatDataAccess]

    @extend_schema(parameters=[IDEMPOTENCY_PARAMETER])
    @idempotent
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Appointment.objects.none()
        qs = Appointment.objects.select_related(
            'lead__user', 'property', 'agent', 'created_by'
        )
        from .scope import scope_appointments              # FBG-002: membership first
        qs = scope_appointments(self.request.user, qs)

        params = self.request.query_params
        if status_f := params.get('status'):
            qs = qs.filter(status=status_f)
        if lead_id := params.get('lead'):
            qs = qs.filter(lead_id=lead_id)
        # FBG-008: a calendar range (start inclusive, end exclusive) and one agent's calendar
        from apps.leads.list_filters import _when
        if (start := _when(params, 'start')) is not None:
            qs = qs.filter(scheduled_at__gte=start)
        if (end := _when(params, 'end')) is not None:
            qs = qs.filter(scheduled_at__lt=end)
        agent = (params.get('agent') or '').strip()
        if agent == 'me':
            mine = getattr(self.request.user, 'agent_profile', None)
            qs = qs.filter(agent=mine) if mine is not None else qs.none()
        elif agent:
            from apps.core.query_params import int_param
            qs = qs.filter(agent_id=int_param(params, 'agent', min_value=1))
        if params.get('upcoming') in ('true', '1'):
            # FBG-055: every active viewing (rescheduled ones included), soonest first
            from apps.viewings.services import ACTIVE
            qs = qs.filter(scheduled_at__gte=timezone.now(), status__in=ACTIVE).order_by('scheduled_at')
        from apps.core.query_params import choice_param
        if (ordering := choice_param(params, 'ordering', ('scheduled_at', '-scheduled_at'))):
            qs = qs.order_by(ordering, 'pk')
        return qs

    @extend_schema(parameters=[
        OpenApiParameter('status', str), OpenApiParameter('lead', str),
        OpenApiParameter('upcoming', bool, description='Active viewings (scheduled, confirmed, rescheduled) from now'),
        OpenApiParameter('start', str, description='ISO date/time: from (inclusive)'),
        OpenApiParameter('end', str, description='ISO date/time: until (exclusive)'),
        OpenApiParameter('agent', str, description='Agent id or `me`'),
        OpenApiParameter('ordering', str, enum=['scheduled_at', '-scheduled_at'])])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(responses={(200, 'text/calendar'): OpenApiResponse(description='iCalendar file')})
    @action(detail=True, methods=['get'], url_path='calendar.ics')
    def calendar_ics(self, request, pk=None):
        """FBG-008: the appointment as a calendar invite for anyone who sees it (agent, staff)."""
        from django.http import HttpResponse
        from apps.viewings.ics import viewing_ics
        appt = self.get_object()
        resp = HttpResponse(viewing_ics(appt), content_type='text/calendar; charset=utf-8')
        resp['Content-Disposition'] = f'attachment; filename="appointment-{appt.pk}.ics"'
        resp['Cache-Control'] = 'private, no-store'
        return resp

    def _save(self, serializer, **extra):
        """Under the agent's calendar lock, so it cannot be double-booked (T-2060)."""
        from apps.viewings import services as V
        old, new = serializer.instance, serializer.validated_data
        get = lambda field, default=None: new.get(field, getattr(old, field, default))
        agent, start = get('agent'), get('scheduled_at')
        moved = old is None or {'agent', 'scheduled_at', 'duration_minutes', 'status'} & new.keys()
        with transaction.atomic():
            if agent and moved and get('status', Appointment.Status.SCHEDULED) in V.ACTIVE and start > timezone.now():
                V.lock_agent(agent.pk)
                try:
                    V.check_free(agent.pk, start, get('duration_minutes', 60), exclude=old.pk if old else None)
                except V.ViewingError as exc:
                    raise ViewingRefused(exc) from exc
            appt = serializer.save(**extra)
            if old is not None and 'scheduled_at' in new:
                V.reset_reminders(appt)
                appt.save(update_fields=['reminder_sent_at', 'day_reminder_sent_at', 'feedback_requested_at'])

    def perform_create(self, serializer):
        self._save(serializer, created_by=self.request.user)

    def perform_update(self, serializer):
        self._save(serializer)

    def _transition(self, request, pk, allowed_from, new_status, extra=None):
        appt = self.get_object()
        if appt.status not in allowed_from:
            return Response(
                {'detail': f"Cannot transition from '{appt.status}' to '{new_status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        fields = {'status': new_status, **(extra or {})}
        for k, v in fields.items():
            setattr(appt, k, v)
        appt.save(update_fields=list(fields.keys()) + ['updated_at'])
        self._notify_appointment(appt, new_status)
        return Response(AppointmentSerializer(appt).data)

    @staticmethod
    def _notify_appointment(appt, new_status):
        try:
            from apps.notifications.services import notify_user
            prop_title = appt.property.title if appt.property else "Property visit"
            from apps.viewings.services import local_text, zone
            scheduled  = local_text(appt.scheduled_at, zone(appt))
            if new_status == 'confirmed':
                notify_user(
                    appt.lead.user,
                    title="Appointment Confirmed",
                    message=f"✅ Your appointment for {prop_title} on {scheduled} has been confirmed.",
                    event_type='appointment_reminders', send_email=True, path=f'/viewings/{appt.pk}',
                    event='viewing.changed', entity=('appointment', appt.pk),
                )
            elif new_status == 'cancelled':
                notify_user(
                    appt.lead.user,
                    title="Appointment Cancelled",
                    message=f"❌ Your appointment for {prop_title} on {scheduled} has been cancelled.",
                    event_type='appointment_reminders', send_email=True, path=f'/viewings/{appt.pk}',
                    event='viewing.changed', entity=('appointment', appt.pk),
                )
            elif new_status == 'rescheduled':
                notify_user(
                    appt.lead.user,
                    title="Appointment Rescheduled",
                    message=f"🔄 Your appointment for {prop_title} has been rescheduled to {scheduled}.",
                    event_type='appointment_reminders', send_email=True, path=f'/viewings/{appt.pk}',
                    event='viewing.changed', entity=('appointment', appt.pk),
                )
        except Exception:
            pass

    @action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        return self._transition(request, pk,
                                allowed_from={Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED},
                                new_status=Appointment.Status.CONFIRMED)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        return self._transition(request, pk,
                                allowed_from={Appointment.Status.SCHEDULED,
                                              Appointment.Status.CONFIRMED,
                                              Appointment.Status.RESCHEDULED},
                                new_status=Appointment.Status.CANCELLED)

    @action(detail=True, methods=['post'])
    def reschedule(self, request, pk=None):
        new_time = request.data.get('scheduled_at')
        if not new_time:
            return Response({'detail': 'scheduled_at is required.'},
                            status=status.HTTP_400_BAD_REQUEST)
        from apps.core.dates import parse_datetime
        dt = parse_datetime(new_time)
        if not dt:
            return Response({'detail': 'Invalid datetime format. Use ISO 8601.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if timezone.is_naive(dt):
            from apps.viewings.services import zone
            dt = dt.replace(tzinfo=zone(self.get_object()))     # local time at the property
        if dt <= timezone.now():
            return Response({'detail': 'scheduled_at must be in the future.'}, status=status.HTTP_400_BAD_REQUEST)
        from apps.viewings import services as V
        appt = self.get_object()
        with transaction.atomic():
            if appt.agent_id:
                V.lock_agent(appt.agent_id)
                try:
                    V.check_free(appt.agent_id, dt, appt.duration_minutes, exclude=appt.pk)
                except V.ViewingError as exc:
                    raise ViewingRefused(exc) from exc
            return self._transition(request, pk, allowed_from=set(V.ACTIVE),
                                    new_status=Appointment.Status.RESCHEDULED,
                                    extra={'scheduled_at': dt, 'reminder_sent_at': None,
                                           'day_reminder_sent_at': None, 'feedback_requested_at': None})

    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None):
        return self._transition(request, pk,
                                allowed_from={Appointment.Status.CONFIRMED,
                                              Appointment.Status.RESCHEDULED,
                                              Appointment.Status.SCHEDULED},
                                new_status=Appointment.Status.COMPLETED)

    @action(detail=True, methods=['post'], url_path='no-show')
    def no_show(self, request, pk=None):
        """The visitor did not come."""
        if self.get_object().scheduled_at > timezone.now():
            return Response({'detail': 'The appointment has not started.'}, status=status.HTTP_400_BAD_REQUEST)
        return self._transition(request, pk,
                                allowed_from={Appointment.Status.CONFIRMED,
                                              Appointment.Status.RESCHEDULED,
                                              Appointment.Status.SCHEDULED},
                                new_status=Appointment.Status.NO_SHOW)

    @extend_schema(request=FeedbackSerializer, responses=FeedbackSerializer(many=True))
    @action(detail=True, methods=['get', 'post'])
    def feedback(self, request, pk=None):
        """GET: feedback of both sides. POST: the agent's own."""
        appt = self.get_object()
        if request.method == 'POST':
            return save_feedback(request, appt, 'agent')
        return Response(FeedbackSerializer(appt.feedback.order_by('side'), many=True).data)


