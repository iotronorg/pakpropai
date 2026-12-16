import ipaddress
import logging

from rest_framework.views import exception_handler as drf_default_handler

logger = logging.getLogger('security.exception_handler')


def _is_internal_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
        return addr.is_loopback or addr.is_private or addr.is_link_local
    except ValueError:
        return False


def security_exception_handler(exc, context):
    from django.core.exceptions import ValidationError as DjangoValidationError
    if isinstance(exc, DjangoValidationError):
        # QA-BE-008: a model field refusing client input (e.g. "abc" for a UUID filter or id) is the
        # client's error: 400 with the field's message, not an unhandled 500.
        from rest_framework.exceptions import ValidationError
        exc = ValidationError(exc.message_dict if hasattr(exc, 'error_dict') else {'detail': exc.messages})
    response = drf_default_handler(exc, context)
    if response is None:
        return response  # unhandled → Django handler500 (apps.core.errors.server_error)

    from apps.core.errors import ApiError, attach_envelope
    if response.status_code in (401, 403) and not isinstance(exc, ApiError) \
            and _is_credential_guess(exc, context.get('request')):
        _record_auth_failure(context.get('request'))

    from rest_framework.exceptions import Throttled
    if isinstance(exc, Throttled) and exc.wait is not None and isinstance(response.data, dict):
        import math
        response.data['retry_after'] = max(1, math.ceil(exc.wait))   # FBG-088: readable without CORS headers
    return attach_envelope(response, exc)  # ADR-017


def _is_credential_guess(exc, request) -> bool:
    """Whether a refusal looks like someone trying credentials, which feeds the address block (QA-BE-038).

    Only a presented credential that is not genuine: a wrong API key, or a JWT whose signature fails (forged,
    tampered, malformed). Ordinary answers do not count, or every person whose access cookie lapsed (a page's
    parallel requests all answer 401 before the refresh) and everyone behind their office address would be
    blocked for five minutes: no credentials (``NotAuthenticated``), a genuine token that expired, a session
    signed out elsewhere, a second factor due, a one-page link, an inactive account, any ``PermissionDenied``
    (CSRF included). Wrong passwords and codes have their own limits (login and OTP throttles).
    """
    from rest_framework.exceptions import AuthenticationFailed
    from rest_framework_simplejwt.exceptions import InvalidToken
    if isinstance(exc, InvalidToken):
        return not _genuine_jwt_presented(request)
    if isinstance(exc, AuthenticationFailed):
        return exc.get_codes() == 'invalid_api_key'
    return False


def _genuine_jwt_presented(request) -> bool:
    """A JWT in the cookie or the bearer header carries our signature (expired or not)."""
    if request is None:
        return False
    import jwt
    from rest_framework_simplejwt.state import token_backend
    raw = [request.COOKIES.get('access_token', '')]
    header = request.META.get('HTTP_AUTHORIZATION', '')
    if header.startswith('Bearer '):
        raw.append(header[7:].strip())
    for token in filter(None, raw):
        try:
            jwt.decode(token, token_backend.get_verifying_key(token), algorithms=[token_backend.algorithm],
                       options={'verify_exp': False, 'verify_aud': False, 'verify_iss': False})
            return True
        except Exception:                                   # bad signature, malformed, wrong algorithm
            continue
    return False


def _record_auth_failure(request):
    if not request:
        return

    from apps.core.client_ip import client_ip              # QA-BE-036: a spoofed header cannot block someone else
    ip = client_ip(request)

    if not ip or _is_internal_ip(ip):
        return

    try:
        from apps.security.rate_limiter import ConsecutiveAuthFailureLimiter
        blocked = ConsecutiveAuthFailureLimiter.record_auth_failure(ip)
        if blocked:
            logger.warning('security_exception_handler: %s auto-blocked after auth failures', ip)
    except Exception as exc_inner:
        logger.warning('security_exception_handler: rate limiter call failed: %s', exc_inner)
