"""
FCM push (T-4100; owner decision 2026-11-30: Firebase Cloud Messaging, HTTP v1 API).

Configure ``FCM_PROJECT_ID`` and ``FCM_SERVICE_ACCOUNT_JSON`` (the service-account JSON, or a
path to it). Without them push is off and the in-app inbox, WhatsApp and email still work.
A push carries the title, a short body and the app path; tokens FCM reports as gone are
deactivated.
"""
from __future__ import annotations

import json
import logging
import os

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
MAX_DEVICES = 10
BODY_CHARS = 180
_DEAD = ('UNREGISTERED', 'INVALID_ARGUMENT', 'NOT_FOUND')


def configured() -> bool:
    return bool(settings.FCM_PROJECT_ID and settings.FCM_SERVICE_ACCOUNT_JSON)


def _credentials_info() -> dict:
    raw = settings.FCM_SERVICE_ACCOUNT_JSON.strip()
    if not raw.startswith('{') and os.path.exists(raw):
        with open(raw, encoding='utf-8') as f:
            raw = f.read()
    return json.loads(raw)


def _access_token() -> str:
    token = cache.get('fcm:access_token')
    if token:
        return token
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    creds = service_account.Credentials.from_service_account_info(_credentials_info(), scopes=[SCOPE])
    creds.refresh(Request())
    cache.set('fcm:access_token', creds.token, 45 * 60)          # tokens live an hour
    return creds.token


def message(token: str, title: str, body: str, data: dict) -> dict:
    body = body if len(body) <= BODY_CHARS else body[:BODY_CHARS - 1].rstrip() + '…'
    return {'message': {'token': token, 'notification': {'title': title[:100], 'body': body},
                        'data': {k: str(v) for k, v in data.items() if v not in (None, '')},
                        'android': {'priority': 'high'}, 'apns': {'payload': {'aps': {'sound': 'default'}}}}}


def send_to_user(user_id, title: str, body: str, data: dict) -> dict:
    """Send to every active device of the user. Returns counts by outcome."""
    from apps.core.metrics import delivery_failed

    from .models import PushDevice
    out = {'sent': 0, 'dead': 0, 'failed': 0}
    if not configured():
        return out
    devices = list(PushDevice.objects.filter(user_id=user_id, is_active=True).order_by('-last_seen_at')[:MAX_DEVICES])
    if not devices:
        return out
    url = f'https://fcm.googleapis.com/v1/projects/{settings.FCM_PROJECT_ID}/messages:send'
    headers = {'Authorization': f'Bearer {_access_token()}', 'Content-Type': 'application/json'}
    for d in devices:
        try:
            r = requests.post(url, json=message(d.token, title, body, data), headers=headers, timeout=10)
        except requests.RequestException as exc:
            logger.warning('push.failed device=%s %s', d.pk, exc.__class__.__name__)
            out['failed'] += 1
            continue
        if r.status_code == 200:
            out['sent'] += 1
            continue
        status = ''
        try:
            status = (r.json().get('error') or {}).get('status', '')
            details = (r.json().get('error') or {}).get('details') or []
            status = next((x.get('errorCode') for x in details if x.get('errorCode')), status)
        except ValueError:
            pass
        if r.status_code in (400, 404) and status in _DEAD:
            PushDevice.objects.filter(pk=d.pk).update(is_active=False)
            out['dead'] += 1
        else:
            out['failed'] += 1
            delivery_failed(data.get('event', ''), 'push', f'http_{r.status_code}')
    return out
