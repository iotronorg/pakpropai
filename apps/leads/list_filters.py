"""
Lead list filters, search, ordering and cursor paging (FBG-015).

``GET leads/`` query parameters (all optional, validated: bad values → 400 field errors):

* ``stage`` (uuid, repeatable or comma separated) · ``status`` · ``intent`` · ``source`` · ``routing_state``
* ``assigned_agent``: an agent id, ``me`` or ``none``
* ``score_min`` / ``score_max`` (0–100) · ``created_after`` / ``created_before`` · ``last_activity_after`` (ISO 8601)
* ``needs_reply`` (``true``/``false``): the newest WhatsApp/CRM message is from the person (FBG-016)
* ``q``: name prefix (case-insensitive) or phone prefix (never matches a withheld contact's phone)
* ``ordering``: ``-created_at`` (default ``-score,-created_at``), ``created_at``, ``-score``, ``score``,
  ``-last_activity_at``, ``last_activity_at``, ``stage``
* paging: page numbers as before; ``cursor`` (or ``paginate=cursor``) switches to cursor paging,
  ``limit`` ≤ 100 (default 25)

Rows gain ``last_activity_at`` (newest message, else stage change, else creation) and
``last_message_preview`` (first 120 characters of the newest message).
"""
from __future__ import annotations

import uuid

from django.db.models import (BooleanField, Case, DateTimeField, F, OuterRef, Q, Subquery, Value, When)
from django.db.models.functions import Coalesce, Greatest, Substr
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import CursorPagination

from apps.core.query_params import choice_param, int_param

from .models import ConversationMessage, Lead

ORDERINGS = {
    '-created_at': ('-created_at', '-id'), 'created_at': ('created_at', 'id'),
    '-score': ('-score', '-created_at'), 'score': ('score', 'created_at'),
    '-last_activity_at': ('-last_activity_at', '-id'), 'last_activity_at': ('last_activity_at', 'id'),
    'stage': ('stage_position', '-created_at'),
}
DEFAULT_ORDERING = ('-score', '-created_at')
PREVIEW = 120
_EPOCH = parse_datetime('1970-01-01T00:00:00+00:00')


def _when(params, name):
    raw = (params.get(name) or '').strip()
    if not raw:
        return None
    try:                                    # FBG-159: a well-formed day the calendar lacks (2026-02-31)
        dt = parse_datetime(raw)            # raises ValueError; treat it as malformed (400, not 500)
        if dt is None:
            day = parse_date(raw)
            if day is not None:
                from datetime import datetime, time
                from django.utils import timezone
                dt = timezone.make_aware(datetime.combine(day, time.min))
    except ValueError:
        dt = None
    if dt is None:
        raise ValidationError({name: 'Use an ISO 8601 date or date-time.'})
    if dt.tzinfo is None:
        from django.utils import timezone
        dt = timezone.make_aware(dt)
    return dt


def _bool(params, name):
    raw = (params.get(name) or '').strip().lower()
    if not raw:
        return None
    if raw in ('true', '1', 'yes'):
        return True
    if raw in ('false', '0', 'no'):
        return False
    raise ValidationError({name: 'Use true or false.'})


def _uuids(params, name):
    values = []
    for raw in params.getlist(name):
        for part in str(raw).split(','):
            part = part.strip()
            if not part:
                continue
            try:
                values.append(uuid.UUID(part))
            except ValueError:
                raise ValidationError({name: 'Must be stage ids (uuid).'})
    return values


def annotate_activity(qs):
    """``last_activity_at``, ``last_message_preview``, ``last_inbound_at``, ``last_outbound_at``, ``latest_session_id``."""
    from apps.whatsapp.models import WhatsAppSession
    sessions = WhatsAppSession.objects.filter(user=OuterRef('user'), organization=OuterRef('organization'))
    msgs = ConversationMessage.objects.filter(lead=OuterRef('pk')).order_by('-created_at')
    inbound = msgs.filter(direction=ConversationMessage.Direction.INBOUND)
    outbound = msgs.filter(direction=ConversationMessage.Direction.OUTBOUND)
    return qs.annotate(
        stage_position=F('stage__position'),
        latest_session_id=Subquery(sessions.order_by('-last_message_at').values('pk')[:1]),      # QA-BE-054
        last_message_at=Subquery(msgs.values('created_at')[:1], output_field=DateTimeField()),
        last_message_preview=Subquery(msgs.annotate(p=Substr('body', 1, PREVIEW)).values('p')[:1]),
        last_inbound_at=Subquery(inbound.values('created_at')[:1], output_field=DateTimeField()),
        last_outbound_at=Subquery(outbound.values('created_at')[:1], output_field=DateTimeField()),
    ).annotate(
        last_activity_at=Greatest(Coalesce('last_message_at', 'created_at'),
                                  Coalesce('stage_changed_at', 'created_at'),
                                  Coalesce('last_contacted_at', 'created_at')),
        needs_reply=Case(When(Q(last_inbound_at__isnull=False) & (
            Q(last_outbound_at__isnull=True) | Q(last_inbound_at__gt=F('last_outbound_at'))), then=Value(True)),
            default=Value(False), output_field=BooleanField()),
    )


def apply(request, qs, *, annotate: bool = True):
    """
    Filter and order a scoped lead queryset from the request's query parameters. ``annotate=False``
    (the pipeline board) skips the activity subqueries and the filters/orderings that need them.
    """
    from .privacy import withheld_q
    p = request.query_params
    if annotate:
        qs = annotate_activity(qs)
    if stages := _uuids(p, 'stage'):
        from . import pipeline
        cond = Q(stage_id__in=stages)
        # the first stage also holds the unstaged leads (T-3030)
        from apps.core.permissions import get_user_org
        org = get_user_org(request.user)
        first = pipeline.first_stage(org) if org is not None else None
        if first is not None and first.pk in stages:
            cond |= Q(organization=org) & (Q(stage__isnull=True) | ~Q(stage__organization=org)
                                           | Q(stage__archived_at__isnull=False))
        qs = qs.filter(cond)
    for name, choices in (('status', Lead.Status.values), ('intent', Lead.Intent.values),
                          ('source', Lead.Source.values), ('routing_state', Lead.RoutingState.values)):
        if (value := choice_param(p, name, choices)) is not None:
            qs = qs.filter(**{name: value})
    agent = (p.get('assigned_agent') or '').strip()
    if agent == 'none':
        qs = qs.filter(assigned_agent__isnull=True)
    elif agent == 'me':
        mine = getattr(request.user, 'agent_profile', None)
        qs = qs.filter(assigned_agent=mine) if mine is not None else qs.none()
    elif agent:
        qs = qs.filter(assigned_agent_id=int_param(p, 'assigned_agent', min_value=1))
    if (lo := int_param(p, 'score_min', max_value=100, clamp=False)) is not None:
        qs = qs.filter(score__gte=lo)
    if (hi := int_param(p, 'score_max', max_value=100, clamp=False)) is not None:
        qs = qs.filter(score__lte=hi)
    if (after := _when(p, 'created_after')) is not None:
        qs = qs.filter(created_at__gte=after)
    if (before := _when(p, 'created_before')) is not None:
        qs = qs.filter(created_at__lt=before)
    if annotate and (active := _when(p, 'last_activity_after')) is not None:
        qs = qs.filter(last_activity_at__gte=active)
    if annotate and (needs := _bool(p, 'needs_reply')) is not None:
        qs = qs.filter(needs_reply=needs)
    q = ' '.join((p.get('q') or '').split())[:80]
    if q:
        digits = ''.join(ch for ch in q if ch.isdigit())
        from .manual import name_q
        cond = name_q(q)
        if len(digits) >= 3:
            cond |= (Q(user__phone__startswith='+' + digits) | Q(user__phone__startswith=digits)) & ~withheld_q()
        qs = qs.filter(cond)
    if not annotate:
        return qs
    ordering = choice_param(p, 'ordering', ORDERINGS)
    return qs.order_by(*(ORDERINGS[ordering] if ordering else DEFAULT_ORDERING))


def wants_cursor(request) -> bool:
    p = request.query_params
    return 'cursor' in p or p.get('paginate') == 'cursor'


class LeadCursorPagination(CursorPagination):
    page_size = 25
    max_page_size = 100
    page_size_query_param = 'limit'
    ordering = DEFAULT_ORDERING

    def get_ordering(self, request, queryset, view):
        order = tuple(queryset.query.order_by) or DEFAULT_ORDERING
        return order
