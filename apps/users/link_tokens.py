"""
Signed link tokens (FBG-014): a WhatsApp or email message links straight to one page
(a viewing, its feedback form, an enquiry thread) without an OTP.

* ``make(user, scope, object_id)`` → an opaque token (Django ``signing``, salted, lifetime
  ``LINK_TOKEN_MAX_AGE``, default 7 days); ``link(...)`` → ``{FRONTEND_URL}/l/<token>``.
* ``POST auth/link-token/exchange/ {token}`` → a **scoped** 30-minute access token (cookie and
  body; no refresh token). Each token works **once**. Only consumer accounts (``client``)
  qualify: team and admin accounts sign in normally (they have more to protect).
* A scoped token is accepted only on its object's API paths and ``auth/me/``
  (``JWTCookieOrHeaderAuthentication`` checks ``link_scope``); anything else → 401
  ``link_scope``, and the page asks the person to sign in.
"""
from __future__ import annotations

import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.cache import cache

SALT = 'fbg014.link-token'
ACCESS_LIFETIME = timedelta(minutes=30)
# scope → (API path prefixes, web page) with {id}
SCOPES = {
    'viewing':          (('/api/v1/viewings/{id}/',), '/viewings/{id}'),
    'viewing_feedback': (('/api/v1/viewings/{id}/',), '/viewings/{id}/feedback'),
    'thread':           (('/api/v1/threads/{id}/',), '/threads/{id}'),
}
ALWAYS = ('/api/v1/auth/me/',)


class LinkTokenError(Exception):
    pass


def make(user, scope: str, object_id) -> str:
    if scope not in SCOPES:
        raise ValueError(f'unknown link scope {scope}')
    return signing.dumps({'u': str(user.pk), 's': scope, 'o': str(object_id), 'n': secrets.token_urlsafe(8)},
                         salt=SALT, compress=True)


def link(user, scope: str, object_id) -> str:
    base = (getattr(settings, 'FRONTEND_URL', '') or '').rstrip('/')
    return f'{base}/l/{make(user, scope, object_id)}'


def page(scope: str, object_id) -> str:
    return SCOPES[scope][1].format(id=object_id)


def exchange(token: str):
    """Returns ``(user, scope, object_id)``; raises :class:`LinkTokenError`."""
    from apps.users.models import User
    try:
        data = signing.loads(token or '', salt=SALT, max_age=settings.LINK_TOKEN_MAX_AGE)
    except signing.SignatureExpired:
        raise LinkTokenError('expired') from None
    except signing.BadSignature:
        raise LinkTokenError('invalid') from None
    if data.get('s') not in SCOPES:
        raise LinkTokenError('invalid')
    user = User.objects.filter(pk=data.get('u'), is_active=True).first()
    if user is None or user.role != 'client':
        raise LinkTokenError('invalid')
    if not cache.add(f'linktok:used:{data["n"]}', 1, timeout=settings.LINK_TOKEN_MAX_AGE):
        raise LinkTokenError('used')
    return user, data['s'], data['o']


def access_token(user, scope: str, object_id):
    from rest_framework_simplejwt.tokens import AccessToken
    tok = AccessToken.for_user(user)
    tok.set_exp(lifetime=ACCESS_LIFETIME)
    tok['link_scope'] = scope
    tok['link_object'] = str(object_id)
    return tok


def path_allowed(token, path: str) -> bool:
    scope = token.get('link_scope')
    if not scope:
        return True
    prefixes, _ = SCOPES.get(scope, ((), ''))
    allowed = tuple(p.format(id=token.get('link_object')) for p in prefixes) + ALWAYS
    return path.startswith(allowed)
