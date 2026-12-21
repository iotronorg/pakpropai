"""
Counting what happens to inbound provider webhooks (KI-110, KI-157).

``@counted(gateway)`` on a view's ``post`` adds one ``realtron_webhook_events_total`` per request. The
view names the outcome with :func:`mark` where the HTTP status does not tell it; otherwise an exception
or 5xx counts as ``error``, a 4xx as ``bad_payload`` and the rest as ``ok``. The WhatsApp webhook counts
per message and keeps its own calls.
"""
from functools import wraps

from .metrics import webhook_events_total


def mark(request, result: str) -> None:
    """``result``: invalid_sig|unconfigured|bad_payload|duplicate|unmatched (see ``metrics``)."""
    request.webhook_result = result


def _default(status_code: int) -> str:
    if status_code >= 500:
        return 'error'
    return 'bad_payload' if status_code >= 400 else 'ok'


def counted(gateway: str):
    def decorate(post):
        @wraps(post)
        def wrapper(self, request, *args, **kwargs):
            result = 'error'
            try:
                response = post(self, request, *args, **kwargs)
                result = getattr(request, 'webhook_result', None) or _default(response.status_code)
                return response
            finally:
                webhook_events_total.labels(gateway=gateway, result=result).inc()
        return wrapper
    return decorate
