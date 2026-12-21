from urllib.parse import parse_qs

from channels.middleware import BaseMiddleware
from asgiref.sync import sync_to_async


def socket_token_acceptable(user, access) -> bool:
    """QA-BE-029: the rules the HTTP authentication applies (``JWTCookieOrHeaderAuthentication``).

    Was: any validly signed access token opened a socket, even of a deactivated account, a signed-out
    session (FBG-080), a sign-in that skipped the second factor (T-1011) or a one-page link (FBG-014).
    """
    from apps.users.mfa import token_acceptable
    from apps.users.sessions import ended
    if not user.is_active or ended(access):
        return False
    if access.get("link_scope"):                           # a link opens one page, never a socket
        return False
    return token_acceptable(user, access)


def session_still_open(user_id, access) -> bool:
    """QA-BE-029: for an open socket: the account is active and its sign-in was not ended (database)."""
    from django.contrib.auth import get_user_model
    from apps.users.sessions import refused
    if not get_user_model().objects.filter(pk=user_id, is_active=True).exists():
        return False
    return access is None or not refused(access)


class JWTAuthMiddleware(BaseMiddleware):
    """
    Reads a JWT from ?token= query param or Authorization header.
    Attaches scope["user"] and scope["org_id"] on success.
    Closes with code 4001 on missing or invalid token.
    """

    async def __call__(self, scope, receive, send):
        if scope["type"] != "websocket":
            await super().__call__(scope, receive, send)
            return

        token = self._extract_token(scope)
        if not token:
            await send({"type": "websocket.close", "code": 4001})
            return

        user, org_id, *rest = await self._authenticate(token)
        if user is None:
            await send({"type": "websocket.close", "code": 4001})
            return

        scope["user"] = user
        scope["org_id"] = str(org_id) if org_id else None
        scope["auth_token"] = rest[0]                      # QA-BE-029: re-checked while the socket is open
        await super().__call__(scope, receive, send)

    def _extract_token(self, scope) -> str | None:
        headers = dict(scope.get("headers", []))
        # 1. Authorization: Bearer header (curl / test clients)
        auth = headers.get(b"authorization", b"").decode()
        if auth.startswith("Bearer "):
            return auth[7:]
        # 2. access_token httpOnly cookie (browsers send all cookies on WS upgrade)
        cookie_header = headers.get(b"cookie", b"").decode()
        for part in cookie_header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == "access_token" and value:
                return value
        # 3. ?token= query param (WebsocketCommunicator tests)
        qs = scope.get("query_string", b"").decode()
        params = parse_qs(qs)
        tokens = params.get("token", [])
        return tokens[0] if tokens else None

    @sync_to_async
    def _authenticate(self, token: str):
        try:
            from rest_framework_simplejwt.tokens import AccessToken
            from django.contrib.auth import get_user_model

            access = AccessToken(token)
            user_id = access["user_id"]
            User = get_user_model()
            user = User.objects.get(id=user_id)
            if not socket_token_acceptable(user, access):
                return None, None
            org_id = self._get_org_id(user)
            return user, org_id, access
        except Exception:
            return None, None

    def _get_org_id(self, user):
        from apps.organizations.membership import primary_membership
        membership = primary_membership(user)
        return membership.organization_id if membership else None
