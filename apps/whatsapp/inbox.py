"""
Unified inbox (FBG-005; API map §15.5): WhatsApp conversations and in-app enquiry threads
in one list, newest activity first, for the conversations the caller may see
(``control.visible_sessions``; threads: ``enquiries.services.responder_q``).

``GET /api/v1/inbox/?filter=needs_reply|ai|mine|unassigned|threads|whatsapp&q=&cursor=&limit=``

Each row: ``kind`` (``whatsapp``/``thread``), ``id``, ``lead_id``, ``contact`` ``{name, phone,
contact_withheld}``, ``assigned_agent``, ``controller``/``controlled_by``, ``needs_reply``,
``handoff_requested_at``, ``last_message`` ``{direction: in|out, preview, at}``, ``unread_count``
(per team member: WhatsApp read markers, threads ``responder_read_at``), ``window_expires_at``,
``opted_out``. ``next_cursor`` pages on.

* needs_reply (WhatsApp): the person wrote last and a person must answer (``AGENT_MANAGED`` or
  a hand-off was requested); threads: the person wrote last.
* ``POST /api/v1/inbox/whatsapp/{id}/read/`` marks a conversation read for the caller (threads:
  ``POST threads/{id}/read/``). ``GET /api/v1/inbox/whatsapp/{id}/presence/`` lists who is there.
"""
from __future__ import annotations

import base64
from datetime import datetime

from django.db.models import (BooleanField, Case, Count, DateTimeField, F, IntegerField, OuterRef, Q, Subquery,
                              Value, When)
from django.db.models.functions import Coalesce, Substr
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

FILTERS = ('needs_reply', 'ai', 'mine', 'unassigned', 'threads', 'whatsapp')
PREVIEW = 120


def _epoch():
    from datetime import timezone as dt_tz
    return datetime(1970, 1, 1, tzinfo=dt_tz.utc)


def encode_cursor(at, pk) -> str:
    return base64.urlsafe_b64encode(f'{at.isoformat()}|{pk}'.encode()).decode()


def decode_cursor(raw: str):
    if not raw:
        return None
    try:
        at, pk = base64.urlsafe_b64decode(raw.encode()).decode().split('|', 1)
        when = parse_datetime(at)
        if when is None:
            raise ValueError
        return when, pk
    except Exception:
        raise ValidationError({'cursor': 'Invalid cursor.'}) from None


def _viewer_org(user):
    from apps.core.scope import org_role
    org, _ = org_role(user)
    return org


def _hidden(user) -> set:
    from apps.leads.models import Lead
    from apps.leads.privacy import withheld_phones
    from apps.leads.scope import scope_leads
    if getattr(user, 'role', None) == 'admin':
        return set()
    return withheld_phones(scope_leads(user, Lead.objects.all()))


def _person(name, phone, hidden) -> dict:
    withheld = bool(phone) and (phone in hidden or phone.lstrip('+') in hidden or f'+{phone.lstrip("+")}' in hidden)
    shown = None if withheld or not phone else ('+' + phone.lstrip('+'))
    return {'name': name or None, 'phone': shown, 'contact_withheld': withheld}


# ── WhatsApp sessions ────────────────────────────────────────────────────────

def sessions_qs(user, *, filt=None, q=''):
    from apps.leads.models import Lead, UnifiedMessage
    from .control import visible_sessions
    from .models import InboxReadMarker, WhatsAppSession as S
    org = _viewer_org(user)
    leads = Lead.objects.filter(user_id=OuterRef('user_id'))
    leads = leads.filter(organization=org) if org is not None else leads.filter(organization_id=OuterRef('organization_id'))
    leads = leads.order_by('-created_at')
    log = UnifiedMessage.objects.filter(session_id=OuterRef('pk')).order_by('-created_at')
    inbound, outbound = log.filter(direction='inbound'), log.filter(direction='outbound')
    marker = InboxReadMarker.objects.filter(user=user, session=OuterRef('pk')).values('read_at')[:1]
    qs = (visible_sessions(user).select_related('user', 'controlled_by')
          .annotate(lead_pk=Subquery(leads.values('pk')[:1]),
                    agent_pk=Subquery(leads.values('assigned_agent_id')[:1]),
                    agent_name=Subquery(leads.values('assigned_agent__name')[:1]),
                    agent_user=Subquery(leads.values('assigned_agent__user_id')[:1]),
                    last_at=Coalesce(Subquery(log.values('created_at')[:1], output_field=DateTimeField()),
                                     'last_message_at'),
                    last_dir=Subquery(log.values('direction')[:1]),
                    last_body=Subquery(log.annotate(p=Substr('body', 1, PREVIEW)).values('p')[:1]),
                    last_in=Subquery(inbound.values('created_at')[:1], output_field=DateTimeField()),
                    last_out=Subquery(outbound.values('created_at')[:1], output_field=DateTimeField()),
                    read_from=Coalesce(Subquery(marker, output_field=DateTimeField()), Value(_epoch()))))
    unread = (UnifiedMessage.objects.filter(session_id=OuterRef('pk'), direction='inbound',
                                            created_at__gt=OuterRef('read_from'))
              .order_by().values('session_id').annotate(c=Count('id')).values('c'))
    qs = qs.annotate(
        unread=Coalesce(Subquery(unread, output_field=IntegerField()), Value(0)),
        needs=Case(When(Q(last_in__isnull=False) & (Q(last_out__isnull=True) | Q(last_in__gt=F('last_out')))
                        & (Q(conversation_mode=S.ConversationMode.AGENT_MANAGED) | Q(handoff_requested_at__isnull=False)),
                        then=Value(True)), default=Value(False), output_field=BooleanField()))
    if filt == 'needs_reply':
        qs = qs.filter(needs=True)
    elif filt == 'ai':
        qs = qs.filter(conversation_mode=S.ConversationMode.AI_MANAGED)
    elif filt == 'mine':
        qs = qs.filter(Q(controlled_by=user) | Q(agent_user=user.pk))
    elif filt == 'unassigned':
        qs = qs.filter(agent_pk__isnull=True)
    if q:
        digits = ''.join(ch for ch in q if ch.isdigit())
        cond = Q(user__name__istartswith=q)
        if len(digits) >= 3:
            cond |= Q(phone__startswith=digits)
        qs = qs.filter(cond)
    return qs


def session_row(s, hidden) -> dict:
    from . import control
    end = control.WINDOW + s.last_inbound_at if s.last_inbound_at else (
        s.last_in + control.WINDOW if s.last_in else None)
    by = s.controlled_by if s.controlled_by_id else None
    return {
        'kind': 'whatsapp', 'id': str(s.pk), 'lead_id': str(s.lead_pk) if s.lead_pk else None,
        'contact': _person(getattr(s.user, 'name', None), s.phone, hidden),
        'assigned_agent': {'id': s.agent_pk, 'name': s.agent_name} if s.agent_pk else None,
        'controller': control.controller(s),
        'controlled_by': {'id': str(by.pk), 'name': by.name or None} if by is not None else None,
        'needs_reply': bool(s.needs), 'handoff_requested_at': s.handoff_requested_at,
        'last_message': {'direction': 'in' if s.last_dir == 'inbound' else 'out', 'preview': s.last_body or '',
                         'at': s.last_at} if s.last_dir else None,
        'unread_count': s.unread, 'window_expires_at': end,
        'window_open': end is not None and end > timezone.now(),
        'opted_out': s.opted_out_at is not None, 'sort_at': s.last_at,
    }


# ── Enquiry threads ──────────────────────────────────────────────────────────

def threads_qs(user, *, filt=None, q=''):
    from apps.enquiries.models import Enquiry
    from apps.enquiries.services import responder_q
    from apps.leads.models import ConversationMessage as CM
    msgs = CM.objects.filter(enquiry_id=OuterRef('pk')).order_by('-created_at')
    unread = (CM.objects.filter(enquiry_id=OuterRef('pk'), direction='inbound',
                                created_at__gt=Coalesce(OuterRef('responder_read_at'), Value(_epoch())))
              .order_by().values('enquiry_id').annotate(c=Count('id')).values('c'))
    qs = (Enquiry.objects.filter(responder_q(user)).select_related('user', 'lead__assigned_agent')
          .annotate(last_at=Coalesce(Subquery(msgs.values('created_at')[:1], output_field=DateTimeField()),
                                     'created_at'),
                    last_dir=Subquery(msgs.values('direction')[:1]),
                    last_body=Subquery(msgs.annotate(p=Substr('body', 1, PREVIEW)).values('p')[:1]),
                    unread=Coalesce(Subquery(unread, output_field=IntegerField()), Value(0))))
    if filt == 'needs_reply':
        qs = qs.filter(last_dir='inbound')
    elif filt == 'mine':
        qs = qs.filter(Q(responder=user) | Q(lead__assigned_agent__user=user))
    elif filt == 'unassigned':
        qs = qs.filter(lead__assigned_agent__isnull=True, responder__isnull=True)
    elif filt == 'ai':
        qs = qs.none()
    if q:
        qs = qs.filter(Q(user__name__istartswith=q) | Q(subject__icontains=q))
    return qs


def thread_row(e, hidden) -> dict:
    agent = e.lead.assigned_agent if e.lead_id and e.lead.assigned_agent_id else None
    contact = _person(getattr(e.user, 'name', None), None, hidden)       # threads never show a phone here
    return {
        'kind': 'thread', 'id': str(e.pk), 'lead_id': str(e.lead_id) if e.lead_id else None,
        'subject': e.subject, 'status': e.status, 'contact': contact,
        'assigned_agent': {'id': agent.pk, 'name': agent.name} if agent is not None else None,
        'controller': 'agent', 'controlled_by': None,
        'needs_reply': e.last_dir == 'inbound', 'handoff_requested_at': None,
        'last_message': {'direction': 'in' if e.last_dir == 'inbound' else 'out', 'preview': e.last_body or '',
                         'at': e.last_at} if e.last_dir else None,
        'unread_count': e.unread, 'window_expires_at': None, 'window_open': None, 'opted_out': False,
        'sort_at': e.last_at,
    }


# ── List ─────────────────────────────────────────────────────────────────────

def _page(qs, cursor, limit):
    if cursor is not None:
        at, pk = cursor
        qs = qs.filter(Q(last_at__lt=at) | Q(last_at=at, pk__lt=pk))
    return list(qs.order_by('-last_at', '-pk')[:limit + 1])


def listing(user, params) -> dict:
    from apps.core.query_params import choice_param, int_param
    filt = choice_param(params, 'filter', FILTERS)
    q = ' '.join((params.get('q') or '').split())[:80]
    limit = int_param(params, 'limit', 25, min_value=1, max_value=100)
    cursor = decode_cursor(params.get('cursor') or '')
    hidden = _hidden(user)
    rows = []
    if filt != 'threads':
        rows += [session_row(s, hidden) for s in _page(sessions_qs(user, filt=filt, q=q), cursor, limit)]
    if filt not in ('whatsapp', 'ai'):
        rows += [thread_row(e, hidden) for e in _page(threads_qs(user, filt=filt, q=q), cursor, limit)]
    rows.sort(key=lambda r: (r['sort_at'], r['id']), reverse=True)
    more = len(rows) > limit
    rows = rows[:limit]
    nxt = encode_cursor(rows[-1]['sort_at'], rows[-1]['id']) if more and rows else None
    for r in rows:
        r.pop('sort_at', None)
    return {'results': rows, 'next_cursor': nxt}


def one(user, session_id) -> dict | None:
    """One WhatsApp conversation in the list's row shape (FBG-064)."""
    s = sessions_qs(user).filter(pk=session_id).first()
    if s is None:
        return None
    row = session_row(s, _hidden(user))
    row.pop('sort_at')
    return row


def mark_read(user, session) -> None:
    from .models import InboxReadMarker
    InboxReadMarker.objects.update_or_create(user=user, session=session, defaults={'read_at': timezone.now()})
