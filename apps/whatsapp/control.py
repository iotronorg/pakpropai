"""
Who may see a WhatsApp conversation, who controls it, the 24 h window, and hand-off
requests (FBG-016, FBG-059, FBG-060; owner decisions 2026-12-02).

* **Scope** (``visible_sessions``): platform admins see all; the organization's STAFF
  see the sessions on its number and those of its leads' people; agents see the
  sessions of the people whose leads they are assigned. Matching is by
  ``session.user`` (sessions store ``92…``, users ``+92…``, so the phone never
  matched: FBG-059).
* **Control**: ``take`` sets ``AGENT_MANAGED`` with ``controlled_by``; another member
  holding it gets 409 unless a manager forces it. Whoever took control can always
  release it, as can the organization's managers (no more 403 once the 3-minute
  lock lapses). The lock is renewed while the controller works (WebSocket ping,
  sends); when it lapses, the beat task hands the conversation back to the AI.
* **Window**: free-form messages only within 24 h of the person's last message
  (``last_inbound_at``); after that a template re-opens it.
"""
from __future__ import annotations

from datetime import timedelta

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

WINDOW = timedelta(hours=24)
LOCK_TTL = 180


def lock_key(session_id) -> str:
    return f'wa:agent_lock:{session_id}'


# ── Scope ────────────────────────────────────────────────────────────────────

def visible_sessions(user, qs=None):
    from apps.core.scope import AGENTS, STAFF, org_role
    from apps.leads.manual import known_people
    from apps.leads.models import Lead
    from .models import WhatsAppSession
    qs = WhatsAppSession.objects.all() if qs is None else qs
    if getattr(user, 'role', None) == 'admin':
        return qs
    org, role = org_role(user)
    # Owner 2026-12-09: chats on the platform number are for platform staff (role admin) only.
    qs = qs.filter(organization__isnull=False)
    if org is not None and role in STAFF:
        # FBG-065: a lead typed in by the team opens none of the person's other chats
        people = known_people(Lead.objects.filter(organization=org))
        return qs.filter(Q(organization=org) | Q(user_id__in=people))
    agent = getattr(user, 'agent_profile', None)
    if agent is not None and (role in AGENTS or role is None and user.role == 'agent'):
        people = Lead.objects.filter(assigned_agent=agent, user__isnull=False)
        if org is not None:
            people = people.filter(organization=org)
        own_number = Q(organization_id__isnull=False, organization_id=getattr(agent, 'organization_id', None)
                       if org is None else org.pk)
        return qs.filter(Q(user_id__in=known_people(people)) | own_number & Q(user_id__in=people.values('user_id')))
    return qs.none()


def actionable_sessions(user):
    """
    Sessions the caller may take or release: the visible ones, plus (for agents) conversations on
    their organization's number whose person has no assigned lead there yet (claiming the queue).
    """
    from apps.core.scope import AGENTS, org_role
    from apps.leads.models import Lead
    from .models import WhatsAppSession
    org, role = org_role(user)
    qs = visible_sessions(user)
    if org is not None and (role in AGENTS or (role is None and getattr(user, 'role', None) == 'agent')):
        assigned = Lead.objects.filter(organization=org, assigned_agent__isnull=False, user__isnull=False)
        claimable = (WhatsAppSession.objects.filter(organization=org)
                     .exclude(user_id__in=assigned.values('user_id')))
        qs = WhatsAppSession.objects.filter(Q(pk__in=qs.values('pk')) | Q(pk__in=claimable.values('pk')))
    return qs


def is_manager(user, session) -> bool:
    """Platform admin, or owner/org admin/team manager of the session's organization."""
    if getattr(user, 'role', None) == 'admin':
        return True
    from apps.core.scope import MANAGERS, org_role
    org, role = org_role(user)
    return org is not None and role in MANAGERS and session.organization_id == org.pk


# ── Window ───────────────────────────────────────────────────────────────────

def last_inbound(session):
    if session is None:
        return None
    if session.last_inbound_at is not None:
        return session.last_inbound_at
    from .history import session_log
    row = session_log(session).filter(direction='inbound').order_by('-created_at').values('created_at').first()
    return row['created_at'] if row else None


def window_expires_at(session):
    at = last_inbound(session)
    return at + WINDOW if at is not None else None


def window_open(session) -> bool:
    end = window_expires_at(session)
    return end is not None and end > timezone.now()


# ── Control ──────────────────────────────────────────────────────────────────

class ControlError(Exception):
    def __init__(self, message, code, status=409, **extra):
        super().__init__(message)
        self.code, self.status, self.extra = code, status, extra


def controller(session) -> str:
    from .models import WhatsAppSession as S
    return 'agent' if session.conversation_mode == S.ConversationMode.AGENT_MANAGED else (
        'blocked' if session.conversation_mode == S.ConversationMode.BLOCKED else 'ai')


def state(session) -> dict:
    """The control fields every inbox row, lead and session answer carries (FBG-016)."""
    by = session.controlled_by if session.controlled_by_id else None
    end = window_expires_at(session)
    return {
        'session_id': str(session.pk),
        'controller': controller(session),
        'controlled_by': {'id': str(by.pk), 'name': by.name or None} if by is not None else None,
        'control_started_at': session.control_started_at,
        'handoff_requested_at': session.handoff_requested_at,
        'handoff_reason': session.handoff_reason or None,
        'window_expires_at': end,
        'window_open': end is not None and end > timezone.now(),
        'opted_out': session.opted_out_at is not None,
    }


def renew(session, user) -> None:
    """Keep the controller's lock alive while they work in the conversation."""
    if session.controlled_by_id == user.pk:
        cache.set(lock_key(session.pk), str(user.pk), timeout=LOCK_TTL)


def take(session, user, *, force: bool = False):
    from .models import WhatsAppSession as S
    if session.conversation_mode == S.ConversationMode.BLOCKED:
        raise ControlError('This conversation is blocked pending a compliance review.', 'whatsapp.session_blocked')
    holder = cache.get(lock_key(session.pk))
    held_by_other = (session.conversation_mode == S.ConversationMode.AGENT_MANAGED
                     and session.controlled_by_id not in (None, user.pk) and holder is not None)
    if held_by_other and not (force and is_manager(user, session)):
        raise ControlError('Another team member is handling this conversation.', 'whatsapp.session_held',
                           held_by=str(session.controlled_by_id))
    cache.set(lock_key(session.pk), str(user.pk), timeout=LOCK_TTL)
    session.conversation_mode = S.ConversationMode.AGENT_MANAGED
    session.controlled_by = user
    session.control_started_at = timezone.now()
    session.handoff_requested_at = None
    session.handoff_reason = ''
    session.save(update_fields=['conversation_mode', 'controlled_by', 'control_started_at',
                                'handoff_requested_at', 'handoff_reason'])
    _changed(session, user)
    return session


def release(session, user):
    from .models import WhatsAppSession as S
    holder = cache.get(lock_key(session.pk))
    took_it = session.controlled_by_id == user.pk or (session.controlled_by_id is None and str(holder) == str(user.pk))
    legacy_owner = getattr(user, 'role', None) == 'developer'
    if not (took_it or is_manager(user, session) or legacy_owner):
        raise ControlError('Only the team member handling this conversation or a manager can hand it back.',
                           'whatsapp.not_controller', status=403)
    cache.delete(lock_key(session.pk))
    session.conversation_mode = S.ConversationMode.AI_MANAGED
    session.controlled_by = None
    session.control_started_at = None
    session.copilot_active = False              # FBG-154: no suggestions once nobody holds the chat
    session.save(update_fields=['conversation_mode', 'controlled_by', 'control_started_at', 'copilot_active'])
    _changed(session, user)
    return session


def revert(session) -> None:
    """The controller's lock lapsed: back to the AI (beat task)."""
    from .models import WhatsAppSession as S
    session.conversation_mode = S.ConversationMode.AI_MANAGED
    session.controlled_by = None
    session.control_started_at = None
    session.copilot_active = False              # FBG-154: also clears a flag a server stop left on
    session.save(update_fields=['conversation_mode', 'controlled_by', 'control_started_at', 'copilot_active'])
    _changed(session, None)


def request_handoff(session, reason: str = 'talk_to_agent') -> None:
    """The person asked for a human (or the AI handed over): flag it for the team."""
    if session is None or session.handoff_requested_at is not None:
        return
    from .models import WhatsAppSession as S
    if session.conversation_mode == S.ConversationMode.AGENT_MANAGED:
        return
    session.handoff_requested_at = timezone.now()
    session.handoff_reason = (reason or '')[:40]
    session.save(update_fields=['handoff_requested_at', 'handoff_reason'])
    from apps.core import realtime
    lead = session_lead(session)
    if lead is not None:                                   # FBG-141: kept, so hand-offs can be counted per period
        from apps.leads.models import LeadActivity
        LeadActivity.objects.create(lead=lead, action=LeadActivity.ActionType.HANDOVER,
                                    meta={'requested': True, 'session_id': str(session.pk),
                                          'reason': session.handoff_reason})
    realtime.emit(session.organization_id, 'handoff.requested',
                  {'lead_id': str(lead.pk) if lead else None, 'session_id': str(session.pk), 'reason': reason},
                  users=realtime.lead_users(lead) if lead else ())
    if lead is not None and lead.assigned_agent_id and lead.assigned_agent.user_id:
        from apps.leads.manual import person_name
        from apps.notifications.services import notify_user
        notify_user(lead.assigned_agent.user, title='A client asked for a person',
                    message=f"{person_name(lead) or 'A client'} asked to talk to someone. "
                            'Open the conversation to take over.',
                    send_whatsapp=False, event='handoff.requested', path=f'/inbox/whatsapp/{session.pk}',
                    entity=('whatsapp_session', session.pk), organization=lead.organization)


def request_handoff_for_phone(phone: str, reason: str = 'talk_to_agent', org=None) -> None:
    """Flag the person's chat with ``org``'s number (``None``: the platform number), never another one."""
    from .models import WhatsAppSession
    digits = (phone or '').lstrip('+')
    session = (WhatsAppSession.objects.filter(phone=digits, organization=org)
               .order_by('-last_message_at').first())
    request_handoff(session, reason)


def session_lead(session):
    if session is None or not session.user_id:
        return None
    from .history import crm_lead
    return crm_lead(session.user, session.organization_id)


def _changed(session, user) -> None:
    from apps.core import realtime
    lead = session_lead(session)
    realtime.emit(session.organization_id, 'control.changed',
                  {'session_id': str(session.pk), 'lead_id': str(lead.pk) if lead else None,
                   'controller': controller(session), 'by': str(user.pk) if user is not None else None},
                  users=realtime.lead_users(lead) if lead else ())
