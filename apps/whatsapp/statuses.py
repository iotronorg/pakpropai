"""
Meta message status webhooks → delivery ticks on the message log (FBG-018).

``value.statuses[]`` items: ``{id, status: sent|delivered|read|failed, timestamp, errors[]}``.
A status only moves forward (sent → delivered → read); ``failed`` replaces ``queued``/``sent``
only. Unknown ids (messages not in the log) are ignored.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone as dt_tz

logger = logging.getLogger(__name__)
RANK = {'': 0, 'queued': 1, 'sent': 2, 'failed': 3, 'delivered': 4, 'read': 5}


def apply(status: dict) -> bool:
    from apps.leads.models import ConversationMessage as CM
    wa_id, new = str(status.get('id') or ''), str(status.get('status') or '')
    if not wa_id or new not in ('sent', 'delivered', 'read', 'failed'):
        return False
    try:
        at = datetime.fromtimestamp(int(status.get('timestamp')), tz=dt_tz.utc)
    except (TypeError, ValueError):
        from django.utils import timezone
        at = timezone.now()
    code = ''
    if new == 'failed':
        errors = status.get('errors') or [{}]
        code = str(errors[0].get('code') or errors[0].get('title') or 'failed')[:40]
    changed = False
    for row in CM.objects.select_related('lead').filter(wa_message_id=wa_id, direction=CM.Direction.OUTBOUND):
        if RANK[new] <= RANK.get(row.delivery_status, 0):
            continue
        CM.objects.filter(pk=row.pk).update(delivery_status=new, status_at=at, error_code=code or row.error_code)
        changed = True
        if row.lead_id:
            from apps.core import realtime
            realtime.lead_event(row.lead, 'message.status', {
                'message_id': str(row.pk), 'status': new,
                'session_id': str(row.session_id) if row.session_id else None})
    return changed
