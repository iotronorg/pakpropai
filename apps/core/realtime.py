"""
Realtime events for the dashboards (FBG-006; API map §15.6).

Every event goes out after the current transaction commits, never raises, and has
the shape ``{type, org_id, at, data}``. Organization events travel on the existing
agent room group (``org_<id>_agent_room``, ``ws/agent/org/{org_id}/``) with an
audience: the listed user ids and, when ``staff`` is true, every STAFF member of the
organization (owner, org admin, team/sales manager, CRM operator). The consumer
filters per connection. Personal events (``notification.created``) go to the
recipient's own group, ``user_<id>``, joined by every agent-room connection.

Events: ``message.inbound``, ``message.outbound``, ``message.status``, ``lead.created``,
``lead.assigned``, ``handoff.requested``, ``control.changed``, ``presence.changed``,
``notification.created``, ``viewing.changed``, ``pending_action.created`` (personal, FBG-152).
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


def org_group(org_id) -> str:
    return f'org_{org_id}_agent_room'


def user_group(user_id) -> str:
    return f'user_{user_id}'


def _send(group: str, message: dict) -> None:
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(group, message)
    except Exception:                                   # realtime is best effort
        logger.warning('realtime.send_failed group=%s type=%s', group, message.get('event', {}).get('type'),
                       exc_info=True)


def envelope(kind: str, data: dict, org_id=None) -> dict:
    return {'type': kind, 'org_id': str(org_id) if org_id else None, 'at': timezone.now().isoformat(),
            'data': data}


def emit(org_id, kind: str, data: dict, *, users=(), staff: bool = True) -> None:
    """Send ``kind`` to the organization's room for ``users`` (+ its STAFF when ``staff``)."""
    if not org_id:
        return
    msg = {'type': 'realtime.event', 'event': envelope(kind, data, org_id),
           'users': [str(u) for u in users if u], 'staff': staff}
    transaction.on_commit(lambda: _send(org_group(org_id), msg))


def to_user(user, kind: str, data: dict, org_id=None) -> None:
    """Send ``kind`` to one person's open dashboards."""
    user_id = getattr(user, 'pk', user)
    if not user_id:
        return
    msg = {'type': 'realtime.event', 'event': envelope(kind, data, org_id), 'users': [str(user_id)],
           'staff': False}
    transaction.on_commit(lambda: _send(user_group(user_id), msg))


def lead_users(lead) -> list:
    """The lead's assigned agent's user id (the rest of the audience is the organization's STAFF)."""
    agent = getattr(lead, 'assigned_agent', None) if getattr(lead, 'assigned_agent_id', None) else None
    return [agent.user_id] if agent is not None and agent.user_id else []


def lead_event(lead, kind: str, data: dict) -> None:
    if lead is not None and lead.organization_id:
        emit(lead.organization_id, kind, {'lead_id': str(lead.pk), **data}, users=lead_users(lead))
