"""
Resend WhatsApp replies that failed to send (KI-114, T-5102; owner decision 2026-11-30).

A reply that could not be sent (Meta error or open circuit) waits in ``MetaLocalBuffer``. Every
two minutes, while the circuit is closed, replies younger than ``WA_RESEND_MAX_AGE_SECONDS``
(1 hour) are sent again if the user's 24-hour window is still open. Older replies are dropped:
a late answer to a question asked an hour ago confuses more than it helps. Documents are not
resent (their uploaded media may have expired); the user can ask again.
"""
from __future__ import annotations

import logging
import time

from django.conf import settings

logger = logging.getLogger(__name__)


def resend_buffered(now: float | None = None) -> dict:
    from apps.core.metrics import whatsapp_buffered_replies_total as M
    from apps.resilience.fallbacks import MetaLocalBuffer
    from apps.resilience.resilience_engine import meta_cloud_api_circuit

    from .client import OrgWhatsAppNotConfigured, WhatsAppSendFailed, get_wa_client, is_within_24h_window

    counts = dict.fromkeys(('resent', 'expired', 'window_closed', 'document', 'failed_again'), 0)
    if meta_cloud_api_circuit.is_open():
        return counts                                  # wait: the buffer expires on its own
    now = now or time.time()
    max_age = settings.WA_RESEND_MAX_AGE_SECONDS
    for org_id in MetaLocalBuffer.buffered_org_ids():
        # QA-BE-066: the client first. An organization without a number now (disconnected, deleted) keeps its
        # replies until they expire, never sends from the platform's number, and does not stop the others.
        org = _org(org_id)
        if org is None and _window_org(org_id) not in (None, 'None'):
            continue
        try:
            client = get_wa_client(org)
        except OrgWhatsAppNotConfigured:
            continue
        entries = MetaLocalBuffer.flush_buffer(org_id)
        for e in entries:
            try:
                outcome = _one(client, e, now, max_age, lambda phone: is_within_24h_window(phone, _window_org(org_id)),
                               WhatsAppSendFailed, org_id)
            except Exception:  # noqa: BLE001 - one reply must not lose the rest, which left the buffer already
                logger.exception('whatsapp.resend_failed org=%s', org_id)
                MetaLocalBuffer.buffer_message(org_id, e['phone'], e['text'], at=e['at'])     # expires in time
                outcome = 'failed_again'
            counts[outcome] += 1
            M.labels(outcome).inc()
    if any(counts.values()):
        logger.info('whatsapp.resend %s', ' '.join(f'{k}={v}' for k, v in counts.items()))
    return counts


def _window_org(org_id):
    """The buffer's key: an organization id, or 'global' for the platform number."""
    return None if org_id in (None, '', 'global') else org_id


def _one(client, e, now, max_age, in_window, send_failed, org_id) -> str:
    from apps.resilience.fallbacks import MetaLocalBuffer
    at = float(e.get('at') or 0)                       # entries from before this change have no time
    if not at or now - at > max_age:
        return 'expired'
    if e.get('kind') == 'document':
        return 'document'
    phone, text = e.get('phone') or '', e.get('text') or ''
    if not in_window(phone):
        return 'window_closed'
    try:
        client.send_text(phone, text, buffer_on_failure=False)
        return 'resent'
    except (send_failed, ValueError):
        MetaLocalBuffer.buffer_message(org_id, phone, text, at=at)   # keeps its age; expires in time
        return 'failed_again'


def _org(org_id: str):
    if _window_org(org_id) in (None, 'None'):
        return None
    from apps.organizations.models import Organization
    return Organization.objects.filter(pk=org_id).first()
