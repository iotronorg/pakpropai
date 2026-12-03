"""
Consent per purpose (FBG-083; owner decision 2026-12-03).

Marketing: no campaigns or re-engagement messages. Analytics: what the person does is not counted.
AI processing: no AI replies, their chats wait for the team. A person who never chose keeps the
normal behaviour, so only an explicit "off" blocks. AI memory has its own endpoint (T-2040).
"""
from __future__ import annotations

from django.utils import timezone

from .models import ConsentRecord

P = ConsentRecord.Purpose
MARKETING, ANALYTICS, AI = P.MARKETING, P.ANALYTICS, P.AI_PROCESSING
EDITABLE = (MARKETING, ANALYTICS, AI)


def allows(user, purpose) -> bool:
    """False only when the person switched ``purpose`` off."""
    if user is None or not getattr(user, 'pk', None):
        return True
    return not ConsentRecord.objects.filter(user=user, purpose=purpose, is_active=False).exists()


def refused_users(purpose):
    """User ids (subquery) of the people who switched ``purpose`` off."""
    return ConsentRecord.objects.filter(purpose=purpose, is_active=False).values('user_id')


def set_choice(user, purpose, granted: bool) -> ConsentRecord:
    now = timezone.now()
    record, _ = ConsentRecord.objects.get_or_create(user=user, purpose=purpose)
    record.is_active = granted
    record.revoked_at = None if granted else now
    if granted:
        record.given_at = now                    # a marketing opt-in later than STOP lifts it
    record.save(update_fields=['is_active', 'revoked_at', 'given_at'])
    return record


def states(user) -> list[dict]:
    rows = {r.purpose: r for r in ConsentRecord.objects.filter(user=user)}
    out = []
    for p in P:
        r = rows.get(p.value)
        out.append({'purpose': p.value, 'label': str(p.label), 'chosen': r is not None,
                    # AI memory is off until granted; the others are on until refused
                    'is_active': r.is_active if r is not None else p != P.AI_MEMORY,
                    'editable': p in EDITABLE,
                    'updated_at': (r.given_at if r.is_active else r.revoked_at) if r is not None else None})
    return out
