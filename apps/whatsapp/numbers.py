"""
Which organization a WhatsApp number belongs to (FBG-070; owner decision 2026-12-03).

``OrgWhatsAppConfig.phone_number_id`` is what an organization typed in. It receives messages only
after Meta listed that number under the organization's own WhatsApp Business Account, using the
organization's own token: then it is copied to ``Organization.wa_phone_number_id``, which is the only
field inbound routing and webhook signatures trust. Two organizations never hold the same number.

``confirm`` runs while going live and from ``POST whatsapp/config/verify/`` (for a later change of
number); ``manage.py confirm_wa_numbers`` runs it for organizations that were set up before.
"""
from __future__ import annotations

import logging

import requests
from django.conf import settings
from django.db import IntegrityError, transaction

logger = logging.getLogger(__name__)

GRAPH_API_BASE = settings.WA_API_URL
MAX_PAGES = 20


class NumberError(Exception):
    """Safe to show: never contains the token or a URL."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


def meta_problem(resp) -> str:
    """A Graph API refusal in words that are safe to store and show (FBG-068)."""
    code = None
    try:
        body = resp.json()
        code = (body.get('error') or {}).get('code') if isinstance(body, dict) else None
    except ValueError:
        pass
    suffix = f', error code {code}' if isinstance(code, int) else ''
    return f'Meta refused the request (HTTP {resp.status_code}{suffix}).'


def org_for_number(phone_number_id: str):
    """The active organization whose confirmed number this is, or None. Database errors propagate."""
    if not phone_number_id:
        return None
    from apps.organizations.models import Organization
    return Organization.objects.filter(wa_phone_number_id=phone_number_id, is_active=True).first()


def numbers_of(waba_id: str, access_token: str) -> set[str]:
    """The phone number ids of a WhatsApp Business Account."""
    found, after = set(), None
    for _ in range(MAX_PAGES):
        params = {'fields': 'id', 'limit': 100, **({'after': after} if after else {})}
        try:
            resp = requests.get(f'{GRAPH_API_BASE}/{waba_id}/phone_numbers', params=params,
                                headers={'Authorization': f'Bearer {access_token}'}, timeout=10)
        except requests.RequestException as exc:
            logger.warning('wa.numbers_unreachable error=%s', type(exc).__name__)
            raise NumberError('Meta could not be reached. Try again later.', 'whatsapp.meta_unreachable') from None
        if resp.status_code != 200:
            raise NumberError(meta_problem(resp), 'whatsapp.meta_refused')
        body = resp.json()
        found |= {str(row.get('id')) for row in body.get('data', [])}
        paging = body.get('paging') or {}
        after = (paging.get('cursors') or {}).get('after') if paging.get('next') else None
        if not after:
            break
    return found


def confirm(org, config) -> bool:
    """
    Make ``config.phone_number_id`` the number ``org`` receives on, once Meta lists it under the
    organization's account. False when there is no number to confirm. Raises :class:`NumberError`.
    """
    from apps.organizations.models import Organization
    number = (config.phone_number_id or '').strip()
    if not number:
        return False
    if not config.waba_id or not config.access_token:
        raise NumberError('Save the WhatsApp Business Account ID and access token first.',
                          'whatsapp.credentials_missing')
    from .client import _wa_phone_id
    if number == (_wa_phone_id() or ''):
        raise NumberError('This number belongs to the platform.', 'whatsapp.number_taken')
    if number not in numbers_of(config.waba_id, config.access_token):
        raise NumberError('Meta does not list this number under your WhatsApp Business Account.',
                          'whatsapp.number_not_yours')
    taken = NumberError('Another organization already uses this number.', 'whatsapp.number_taken')
    if Organization.objects.filter(wa_phone_number_id=number).exclude(pk=org.pk).exists():
        raise taken
    try:
        with transaction.atomic():
            Organization.objects.filter(pk=org.pk).update(wa_phone_number_id=number)
    except IntegrityError:                      # confirmed elsewhere at the same moment
        raise taken from None
    org.wa_phone_number_id = number
    logger.info('wa.number_confirmed org=%s', org.pk)
    return True


def release(org) -> None:
    """The organization removed its number: it stops receiving on it."""
    from apps.organizations.models import Organization
    Organization.objects.filter(pk=org.pk).update(wa_phone_number_id='')
    org.wa_phone_number_id = ''
