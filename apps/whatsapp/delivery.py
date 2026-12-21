"""
Outbox handlers for dashboard sends (FBG-017 templates, FBG-013/025 images and listing cards).

Each payload names the message-log row (``message_id``) it delivers: on success the row
gets Meta's id and ``delivery_status=sent``; when Meta refuses for good it is marked
``failed`` with the error code (later ticks come from status webhooks, FBG-018).
"""
from __future__ import annotations

import requests
from django.utils import timezone

from apps.core.outbox import PermanentDeliveryError


def _row(payload):
    from apps.leads.models import ConversationMessage
    row = ConversationMessage.objects.select_related('organization', 'lead').filter(
        pk=payload.get('message_id')).first()
    if row is None:
        raise PermanentDeliveryError('message row is gone')
    return row


def _client(row):
    from .client import OrgWhatsAppNotConfigured, get_wa_client
    org = row.organization or (row.lead.organization if row.lead_id else None)
    try:
        return get_wa_client(org)
    except OrgWhatsAppNotConfigured as exc:     # never sent from the platform number instead
        _failed(row, exc, 'whatsapp_not_configured')


def _done(row, resp) -> str:
    from apps.leads.models import ConversationMessage as CM
    wa_id = ((resp or {}).get('messages') or [{}])[0].get('id', '') if isinstance(resp, dict) else ''
    if not wa_id:
        raise RuntimeError('WhatsApp did not confirm the message')          # retried
    CM.objects.filter(pk=row.pk).update(wa_message_id=wa_id, delivery_status=CM.DeliveryStatus.SENT,
                                        status_at=timezone.now())
    _status_event(row, CM.DeliveryStatus.SENT)
    return wa_id


def _failed(row, exc, code='send_failed'):
    from apps.leads.models import ConversationMessage as CM
    CM.objects.filter(pk=row.pk).update(delivery_status=CM.DeliveryStatus.FAILED, status_at=timezone.now(),
                                        error_code=code[:40])
    _status_event(row, CM.DeliveryStatus.FAILED)
    raise PermanentDeliveryError(str(exc)) from exc


def _status_event(row, status):
    from apps.core import realtime
    if row.lead_id:
        realtime.lead_event(row.lead, 'message.status', {'message_id': str(row.pk), 'status': status,
                                                         'session_id': str(row.session_id) if row.session_id else None})


def _permanent(exc) -> bool:
    status = getattr(getattr(exc, 'response', None), 'status_code', None)
    return isinstance(status, int) and 400 <= status < 500 and status != 429


def deliver_template(msg, payload) -> str:
    row = _row(payload)
    params = [{'type': 'text', 'text': v} for v in payload.get('variables') or []]
    components = [{'type': 'body', 'parameters': params}] if params else []
    try:
        resp = _client(row).send_template(payload['phone'], payload['name'], payload.get('language') or 'en',
                                          components)
    except requests.HTTPError as exc:
        if _permanent(exc):
            _failed(row, exc, 'template_rejected')
        raise
    return _done(row, resp)


def deliver_image(msg, payload) -> str:
    from .client import WhatsAppSendFailed
    row = _row(payload)
    client = _client(row)
    try:
        if payload.get('link'):
            resp = client.send_image(payload['phone'], link=payload['link'], caption=payload.get('caption', ''))
        else:
            resp = client.send_text(payload['phone'], payload.get('caption', ''), buffer_on_failure=False)
    except ValueError as exc:                                     # the window closed meanwhile
        _failed(row, exc, 'window_closed')
    except requests.HTTPError as exc:
        if _permanent(exc):
            _failed(row, exc)
        raise
    except WhatsAppSendFailed:
        raise
    return _done(row, resp)
