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
    if response.status_code in (401, 403) and not isinstance(exc, ApiError):
        _record_auth_failure(context.get('request'))

    from rest_framework.exceptions import Throttled
    if isinstance(exc, Throttled) and exc.wait is not None and isinstance(response.data, dict):
        import math
        response.data['retry_after'] = max(1, math.ceil(exc.wait))   # FBG-088: readable without CORS headers
    return attach_envelope(response, exc)  # ADR-017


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
