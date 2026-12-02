"""
Conversation presence (FBG-026): who is looking at or typing in a WhatsApp conversation, so two
team members do not answer at once. Kept in the cache (Redis in production) with a short TTL;
clients re-send ``viewing`` every ~20 s while the conversation is open.
"""
from __future__ import annotations

import time

from django.core.cache import cache

STATES = ('viewing', 'typing', 'left')
TTL = 45


def _key(session_id) -> str:
    return f'presence:wa:{session_id}'


def mark(session_id, user, state: str) -> list[dict]:
    """Record ``user``'s state in the conversation; returns who is there now."""
    now = time.time()
    entries = {k: v for k, v in (cache.get(_key(session_id)) or {}).items() if v.get('at', 0) > now - TTL}
    if state == 'left':
        entries.pop(str(user.pk), None)
    else:
        entries[str(user.pk)] = {'name': getattr(user, 'name', '') or None, 'state': state, 'at': now}
    cache.set(_key(session_id), entries, timeout=TTL)
    return viewers_from(entries)


def viewers(session_id) -> list[dict]:
    now = time.time()
    return viewers_from({k: v for k, v in (cache.get(_key(session_id)) or {}).items() if v.get('at', 0) > now - TTL})


def viewers_from(entries: dict) -> list[dict]:
    return [{'user_id': uid, 'name': v.get('name'), 'state': v.get('state')} for uid, v in entries.items()]
