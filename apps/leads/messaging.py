"""
Messages a team member sends to a lead's person on WhatsApp from the dashboard
(FBG-060, FBG-017, FBG-012, FBG-013, FBG-025; owner decisions 2026-12-02).

* Free text (``send_text``): only inside the 24 h window, else 409 ``whatsapp.window_closed``.
  When WhatsApp refuses → 502 ``whatsapp.send_failed`` and **nothing is recorded**. Up to
  three ``buttons`` send an interactive message (text with numbered options as fallback).
* Template (``queue_template``): re-opens a closed window; only approved templates
  (``WHATSAPP_AGENT_TEMPLATES``) → 409 ``whatsapp.template_not_approved``; queued in the
  outbox (``whatsapp.template``), 201 ``status: queued``; 20 per member per hour.
* Listing card (``queue_listing``): photo + caption + link inside the window (outbox
  ``whatsapp.image``; text when the listing has no photo).
* ``Idempotency-Key`` (header): the same key from the same member returns the first
  message (200) instead of sending twice. Required for templates.
* A person who sent STOP (FBG-043) is still answered inside the window but gets no template.
"""
from __future__ import annotations

import hashlib
import logging
import re

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.errors import ApiError

from .models import ConversationMessage as CM

logger = logging.getLogger(__name__)
TEMPLATE_RATE = 20
SEND_CLAIM_S = 120                      # longer than a send with its retries can take


def idempotency_key(request, *, required: bool = False) -> str:
    key = (request.headers.get('Idempotency-Key') or '').strip()[:100]
    if required and not key:
        raise ApiError('Send an Idempotency-Key header.', 'idempotency_key_required', 400)
    return key


def replay(user, key: str):
    return CM.objects.filter(sender=user, idempotency_key=key).first() if key else None


def _context(lead):
    from .contacts import sessions
    from .privacy import withheld
    if withheld(lead):
        raise ApiError('This person stopped sharing contact details. Answer in the thread.',
                       'lead.contact_withheld', 409)
    if not lead.user_id or not lead.user.phone:
        raise ApiError('This person has no WhatsApp number.', 'whatsapp.no_phone', 409)
    from apps.whatsapp.client import OrgWhatsAppNotConfigured, org_can_send
    if not org_can_send(lead.organization):       # own number only: never the platform's
        raise ApiError(OrgWhatsAppNotConfigured.message, OrgWhatsAppNotConfigured.code, 409)
    session = sessions(lead.user, lead.organization_id).order_by('-last_message_at').first()
    return lead.user.phone.lstrip('+'), session


def _check_window(session):
    from apps.whatsapp import control
    if not control.window_open(session):
        end = control.window_expires_at(session)
        raise ApiError('The 24-hour WhatsApp window is closed. Send an approved template to re-open it.'
                       + (f' It closed at {end.isoformat()}.' if end else ''), 'whatsapp.window_closed', 409)


def _record(lead, session, user, *, body, key, status, wa_id='', msg_type='text', media_url=''):
    from apps.whatsapp.history import record
    try:
        with transaction.atomic():
            msg = record(session, direction=CM.Direction.OUTBOUND, body=body, sender=user, wa_message_id=wa_id,
                         lead=lead, organization_id=lead.organization_id, msg_type=msg_type, media_url=media_url)
            CM.objects.filter(pk=msg.pk).update(delivery_status=status, status_at=timezone.now(),
                                                idempotency_key=key or '')
    except IntegrityError:                    # the same key raced in: answer with the first message
        existing = replay(user, key)
        if existing is None:
            raise
        return existing
    msg.refresh_from_db()
    return msg


def _after_send(lead, session, user, msg):
    from apps.core import realtime
    from apps.whatsapp import control
    lead.last_contacted_at = timezone.now()
    lead.save(update_fields=['last_contacted_at'])
    if session is not None:
        control.renew(session, user)
    realtime.lead_event(lead, 'message.outbound', {'session_id': str(session.pk) if session else None,
                                                   'message_id': str(msg.pk), 'by': 'agent',
                                                   'status': msg.delivery_status})


def _wa_id(resp) -> str:
    return ((resp or {}).get('messages') or [{}])[0].get('id', '') if isinstance(resp, dict) else ''


def fallback_text(body: str, options: list[str]) -> str:
    """Interactive choices as plain text (when interactive messages are off or refused)."""
    lines = '\n'.join(f'{n}. {title}' for n, title in enumerate(options, 1))
    return f'{body}\n\n{lines}\n\nReply with the number or the words.'


def interactive_enabled() -> bool:
    from apps.config.services import SystemConfigService
    return bool(SystemConfigService.get_features().get('feature_wa_interactive', True))


def send_text(lead, user, body: str, *, key: str = '', buttons=None):
    """Send now; raises ``ApiError`` (409/502) and records nothing when it did not go out."""
    if not key:
        return _send_text(lead, user, body, key='', buttons=buttons)
    # QA-BE-067: claimed before the send. Two requests with one key at the same time both sent the message.
    claim = f'wa:send:{user.pk}:{hashlib.sha256(key.encode()).hexdigest()}'
    if not cache.add(claim, 1, SEND_CLAIM_S):
        raise ApiError('This message is still being sent.', 'idempotency_request_in_progress', 409)
    try:
        return _send_text(lead, user, body, key=key, buttons=buttons)
    finally:
        cache.delete(claim)


def _send_text(lead, user, body: str, *, key: str, buttons):
    if (prior := replay(user, key)) is not None:
        return prior, False
    phone, session = _context(lead)
    _check_window(session)
    from apps.whatsapp.client import OrgWhatsAppNotConfigured, WhatsAppSendFailed, get_wa_client
    try:
        client = get_wa_client(lead.organization)
    except OrgWhatsAppNotConfigured as exc:
        raise ApiError(exc.message, exc.code, 409) from None
    buttons = [str(b).strip() for b in (buttons or []) if str(b).strip()][:3]
    msg_type, logged = 'text', body
    try:
        if buttons and interactive_enabled():
            try:
                resp = client.send_interactive_buttons(phone, body, [(f'b{n}', t) for n, t in enumerate(buttons, 1)],
                                                       window=False)
                msg_type, logged = 'interactive', body + '\n' + ' | '.join(f'[{b}]' for b in buttons)
            except WhatsAppSendFailed:
                resp = client.send_text(phone, fallback_text(body, buttons), skip_window_check=True,
                                        buffer_on_failure=False)
                logged = fallback_text(body, buttons)
        elif buttons:
            logged = fallback_text(body, buttons)
            resp = client.send_text(phone, logged, skip_window_check=True, buffer_on_failure=False)
        else:
            resp = client.send_text(phone, body, skip_window_check=True, buffer_on_failure=False)
    except ValueError:
        raise ApiError('The 24-hour WhatsApp window is closed.', 'whatsapp.window_closed', 409) from None
    except Exception as exc:
        logger.warning('dashboard send failed lead=%s: %s', lead.pk, exc)
        raise ApiError("WhatsApp didn't accept the message. Nothing was sent; try again.",
                       'whatsapp.send_failed', 502) from None
    wa_id = _wa_id(resp)
    if not wa_id:
        raise ApiError("WhatsApp didn't accept the message. Nothing was sent; try again.",
                       'whatsapp.send_failed', 502)
    msg = _record(lead, session, user, body=logged, key=key, status=CM.DeliveryStatus.SENT, wa_id=wa_id,
                  msg_type=msg_type)
    _after_send(lead, session, user, msg)
    return msg, True


# ── Templates (FBG-017) ──────────────────────────────────────────────────────

_TEMPLATE_VALUE_RE = re.compile(r'{{\s*(\d+)\s*}}')


def approved_templates() -> list[str]:
    """The platform allow-list (``WHATSAPP_AGENT_TEMPLATES``). Empty = no extra narrowing (FBG-091)."""
    return [t for t in getattr(settings, 'WHATSAPP_AGENT_TEMPLATES', []) if t]


def _value_count(components) -> int:
    found = set()
    for c in components or []:
        if str(c.get('type', '')).upper() in ('BODY', 'HEADER') and c.get('text'):
            found.update(_TEMPLATE_VALUE_RE.findall(c['text']))
    return len(found)


def agent_templates(org) -> list[dict]:
    """
    FBG-091 (owner 2026-12-08): the templates team members may send from a lead are the
    organization's own Meta-APPROVED templates, without the MARKETING category (campaigns only).
    The platform allow-list, when set, narrows the list further.
    """
    if org is None:
        return []
    from apps.campaigns.campaign_manager import MetaTemplateFetcher
    allow = set(approved_templates())
    rows = []
    for t in MetaTemplateFetcher().list_templates(org):
        if str(t.category or '').upper() == 'MARKETING' or (allow and t.name not in allow):
            continue
        body = next((c.get('text', '') for c in t.components or [] if str(c.get('type', '')).upper() == 'BODY'), '')
        rows.append({'name': t.name, 'language': t.language, 'category': t.category, 'body': body,
                     'value_count': _value_count(t.components), 'components': t.components})
    return rows


def _pick_template(org, name: str, language: str) -> dict:
    same = [t for t in agent_templates(org) if t['name'] == name]
    if not same:
        raise ApiError('That template is not approved for agent use.', 'whatsapp.template_not_approved', 409)
    lang = (language or '').strip()
    for match in (lambda t: t['language'] == lang,
                  lambda t: lang and t['language'].split('_')[0] == lang.split('_')[0]):
        if found := [t for t in same if match(t)]:
            return found[0]
    if len(same) == 1 and not lang:
        return same[0]
    raise ApiError(f'Choose one of the languages of {name}: {", ".join(t["language"] for t in same)}.',
                   'whatsapp.template_language', 409)


def queue_template(lead, user, *, name: str, language: str = '', variables=(), key: str):
    if (prior := replay(user, key)) is not None:
        return prior, False
    name = (name or '').strip()
    template = _pick_template(lead.organization, name, language)
    language = template['language']
    if len(variables or []) != template['value_count']:
        raise ApiError(f'{name} needs {template["value_count"]} value(s).', 'whatsapp.template_values', 400)
    variables = [str(v)[:200] for v in (variables or [])][:10]
    phone, session = _context(lead)
    if session is not None and session.opted_out_at is not None:
        raise ApiError('This person sent STOP; templates are paused until they write again.',
                       'whatsapp.opted_out', 409)
    rate_key = f'wa:tpl:{user.pk}:{timezone.now():%Y%m%d%H}'
    cache.add(rate_key, 0, 3700)
    if cache.incr(rate_key) > TEMPLATE_RATE:
        raise ApiError('Too many templates this hour.', 'whatsapp.rate_limited', 429)
    from apps.core import outbox
    body = f'[template] {name}' + (f': {", ".join(variables)}' if variables else '')
    with transaction.atomic():
        msg = _record(lead, session, user, body=body, key=key, status=CM.DeliveryStatus.QUEUED, msg_type='template')
        outbox.enqueue('whatsapp.template', {'message_id': str(msg.pk), 'phone': phone, 'name': name,
                                             'language': language or 'en', 'variables': variables},
                       key=f'wa-template:{msg.pk}', organization_id=lead.organization_id)
        from apps.core.models import AuditLog
        AuditLog.log(actor=user, action=AuditLog.Action.CREATE, target=lead,
                     detail=f'WhatsApp template {name} sent', request=None)
    _after_send(lead, session, user, msg)
    return msg, True


# ── Listing card (FBG-025) ───────────────────────────────────────────────────

def frontend_url(path: str) -> str:
    base = (getattr(settings, 'FRONTEND_URL', '') or '').rstrip('/')
    return f'{base}{path}' if base else path


def _media_url(file) -> str:
    try:
        url = file.url if file else ''
    except Exception:
        return ''
    if url.startswith('/'):
        base = (getattr(settings, 'PUBLIC_API_URL', '') or getattr(settings, 'BACKEND_URL', '') or '').rstrip('/')
        url = f'{base}{url}' if base else ''
    return url


def listing_card(prop) -> tuple[str, str]:
    """
    ``(caption, image_url)`` for a listing: title, price, place and its public link. The price
    reads as on the public page: "Price on request" when hidden, rents with their period (FBG-169).
    """
    from apps.properties.listing_search import price_text
    price = price_text(prop) if prop.price or prop.price_on_request else ''
    place = ', '.join(x for x in (getattr(prop, 'location', ''), getattr(prop, 'city', '')) if x)
    link = frontend_url(f'/listings/{prop.pk}')
    caption = '\n'.join(x for x in (f'*{prop.title}*', price, place, link) if x)
    first = prop.images.order_by('order', 'pk').first()
    image = _media_url(first.image) if first is not None else ''
    return caption, image


def queue_listing(lead, user, prop, *, note: str = '', key: str = ''):
    if (prior := replay(user, key)) is not None:
        return prior, False
    phone, session = _context(lead)
    _check_window(session)
    caption, image = listing_card(prop)
    if note:
        caption = f'{note.strip()[:500]}\n\n{caption}'
    from apps.core import outbox
    with transaction.atomic():
        msg = _record(lead, session, user, body=caption, key=key, status=CM.DeliveryStatus.QUEUED,
                      msg_type='image' if image else 'text', media_url=image if image.startswith('http') else '')
        outbox.enqueue('whatsapp.image', {'message_id': str(msg.pk), 'phone': phone, 'caption': caption,
                                          'link': image if image.startswith('http') else ''},
                       key=f'wa-image:{msg.pk}', organization_id=lead.organization_id)
    _after_send(lead, session, user, msg)
    return msg, True
