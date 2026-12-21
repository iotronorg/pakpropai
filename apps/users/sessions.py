"""
The devices a person is signed in on (FBG-080).

One :class:`UserSession` per sign-in, named in the refresh and access tokens (``sid``). A session from
before this has none and gets one at its next refresh. Signing a session out blacklists its refresh
token and refuses its access tokens at once (cache; without the cache they end within 15 minutes).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)
CLAIM = 'sid'


def _key(sid) -> str:
    return f'auth:session_ended:{sid}'


def _device(request) -> dict:
    if request is None:
        return {}
    import ipaddress
    from apps.security.middleware import _get_client_ip
    try:
        ip = str(ipaddress.ip_address(_get_client_ip(request)))
    except ValueError:
        ip = None
    return {'user_agent': request.META.get('HTTP_USER_AGENT', '')[:300], 'ip': ip}


def _expiry(refresh):
    return datetime.fromtimestamp(refresh['exp'], tz=dt_timezone.utc)


def start(user, refresh, request=None) -> None:
    """Record the sign-in and name it in ``refresh`` (before the cookies are written)."""
    from .models import UserSession
    row = UserSession.objects.create(user=user, jti=refresh['jti'], expires_at=_expiry(refresh), **_device(request))
    refresh[CLAIM] = str(row.pk)


def renewed(user, refresh, request=None) -> None:
    """``refresh`` was rotated: keep the same session under the new token id."""
    from .models import UserSession
    n = UserSession.objects.filter(pk=refresh.get(CLAIM), user=user, ended_at__isnull=True).update(
        jti=refresh['jti'], expires_at=_expiry(refresh), last_used_at=timezone.now(), **_device(request)) \
        if refresh.get(CLAIM) else 0
    if not n:
        start(user, refresh, request)


def ended(token) -> bool:
    """The session of this access or refresh token was signed out."""
    sid = token.get(CLAIM)
    if not sid:
        return False
    try:
        return bool(cache.get(_key(sid)))
    except Exception:                                       # cache down: the token ends by itself
        logger.warning('session check skipped: cache unavailable')
        return False


def refused(refresh) -> bool:
    """For a refresh: the database decides."""
    from .models import UserSession
    sid = refresh.get(CLAIM)
    return bool(sid) and not UserSession.objects.filter(pk=sid, ended_at__isnull=True).exists()


def live(user):
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
    from .models import UserSession
    out = BlacklistedToken.objects.filter(token__user=user).values('token__jti')
    return UserSession.objects.filter(user=user, ended_at__isnull=True, expires_at__gt=timezone.now()) \
        .exclude(jti__in=out).order_by('-last_used_at')


def end(rows) -> int:
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    rows = list(rows)
    if not rows:
        return 0
    from .models import UserSession
    UserSession.objects.filter(pk__in=[r.pk for r in rows]).update(ended_at=timezone.now())
    for token in OutstandingToken.objects.filter(jti__in=[r.jti for r in rows]):
        BlacklistedToken.objects.get_or_create(token=token)
    seconds = int(settings.SIMPLE_JWT['ACCESS_TOKEN_LIFETIME'].total_seconds()) + 60
    try:
        cache.set_many({_key(r.pk): 1 for r in rows}, seconds)
    except Exception:
        logger.warning('sessions ended, but access tokens stay valid until they expire: cache unavailable')
    return len(rows)


# ── API ──────────────────────────────────────────────────────────────────────

class SessionRowSerializer(serializers.Serializer):
    id           = serializers.UUIDField()
    device       = serializers.CharField(source='user_agent', help_text='The browser\'s user agent')
    ip           = serializers.CharField(allow_null=True)
    created_at   = serializers.DateTimeField()
    last_used_at = serializers.DateTimeField()
    expires_at   = serializers.DateTimeField()
    current      = serializers.SerializerMethodField()

    def get_current(self, obj) -> bool:
        return str(obj.pk) == self.context.get('sid')


class SessionListSerializer(serializers.Serializer):
    results = SessionRowSerializer(many=True)


def _sid(request):
    """The caller's own session, from the access token or else the refresh cookie."""
    auth = getattr(request, 'auth', None)
    sid = auth.get(CLAIM) if hasattr(auth, 'get') else None
    return str(sid) if sid else None


class AuthSessionsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=SessionListSerializer, operation_id='auth_sessions_list',
                   description='Where you are signed in (FBG-080). A sign-in from before this feature '
                               'appears after its next token refresh.')
    def get(self, request):
        rows = live(request.user)[:100]
        return Response({'results': SessionRowSerializer(rows, many=True, context={'sid': _sid(request)}).data})

    @extend_schema(operation_id='auth_sessions_end_others', responses={200: OpenApiResponse(description='{ended: number}')},
                   description='Sign out everywhere except here.')
    def delete(self, request):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
        from .models import UserSession
        sid = _sid(request)
        rows = live(request.user)
        n = end(rows.exclude(pk=sid) if sid else rows)
        # sign-ins with no session row yet
        keep = UserSession.objects.filter(pk=sid).values_list('jti', flat=True) if sid else []
        for token in OutstandingToken.objects.filter(user=request.user, expires_at__gt=timezone.now(),
                                                     blacklistedtoken__isnull=True).exclude(jti__in=list(keep)):
            BlacklistedToken.objects.get_or_create(token=token)
        return Response({'ended': n})


class AuthSessionView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id='auth_session_end', responses={204: None, 404: OpenApiResponse(description='Not one of your sessions')},
                   description='Sign one device out.')
    def delete(self, request, pk):
        if not end(live(request.user).filter(pk=pk)):
            raise NotFound('Session not found.')
        response = Response(status=204)
        if str(pk) == _sid(request):
            from .views import _clear_auth_cookies
            _clear_auth_cookies(response)
        return response
