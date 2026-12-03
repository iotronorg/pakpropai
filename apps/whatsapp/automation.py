"""
Whether WhatsApp answers by itself (FBG-066, FBG-083; owner decisions 2026-12-03).

* ``ai_enabled`` off: the AI stays silent for the organization; the message waits for the team.
* ``auto_reply_enabled`` off: no automatic reply of any kind (the AI included).
* AI consent withdrawn by the person: the AI stays silent for them, everywhere.

STOP/START answers and sign-in codes are always sent.
"""
from __future__ import annotations


def _config(org):
    if org is None:
        return None
    from .models import OrgWhatsAppConfig
    return OrgWhatsAppConfig.objects.filter(organization=org).only('ai_enabled', 'auto_reply_enabled').first()


def auto_replies(org) -> bool:
    cfg = _config(org)
    return cfg is None or cfg.auto_reply_enabled


def ai_replies(org, user=None) -> bool:
    """False: the person's message is kept for the team and the AI does not read it."""
    cfg = _config(org)
    if cfg is not None and not (cfg.ai_enabled and cfg.auto_reply_enabled):
        return False
    from apps.compliance import consent
    return consent.allows(user, consent.AI)


def ai_replies_to(phone: str, org) -> bool:
    """The same for a phone as WhatsApp sends it (digits only)."""
    from apps.users.models import User
    return ai_replies(org, User.objects.filter(phone=f'+{phone.lstrip("+")}').first())
