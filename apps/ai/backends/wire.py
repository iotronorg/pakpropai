"""
JSON over HTTP to a provider an organization configured (ADR-115).

Every call goes through ``apps.core.outbound`` (the peer address is checked on the open socket). One retry on
429/5xx; failures become ``ProviderError`` with no trace of the request, which carries the key.
"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from django.conf import settings

from apps.core import outbound

from .errors import ProviderError, classify, from_status

MAX_BYTES = 8 * 1024 * 1024
RETRY_AFTER_MAX_S = 2.0


_until: ContextVar[float | None] = ContextVar('ai_wire_until', default=None)


@contextmanager
def time_limit(seconds: float):
    """All provider calls inside share ``seconds`` (QA-BE-045): retries, refused parameters and tool steps
    each start a new call, and together they must not hold a thread longer than this. The nearest end wins."""
    end, outer = time.monotonic() + seconds, _until.get()
    token = _until.set(end if outer is None else min(end, outer))
    try:
        yield
    finally:
        _until.reset(token)


def _left(timeout: float) -> float:
    end = _until.get()
    if end is None:
        return timeout
    left = end - time.monotonic()
    if left < 1:
        raise ProviderError('timeout')
    return min(timeout, left)


def host_allowed(url: str) -> bool:
    """The operator allow-listed this internal host (``host`` or ``host:port``)."""
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or '').lower(), parts.port or (443 if parts.scheme == 'https' else 80)
    except ValueError:
        return False
    allowed = {h.strip().lower() for h in getattr(settings, 'AI_LOCAL_ALLOWED_HOSTS', ()) if h.strip()}
    return bool(host) and (host in allowed or f'{host}:{port}' in allowed)


def request(method: str, url: str, *, headers: dict, timeout: float, allow_listed: bool = False, **kwargs) -> dict:
    """``allow_listed``: the provider may live on an operator-approved internal host (Local only)."""
    guarded = not (allow_listed and host_allowed(url))
    for attempt in (1, 2):
        seconds = _left(timeout)
        try:
            status, body, answer_headers = outbound.bounded(method, url, headers=headers, timeout=seconds,
                                                            max_bytes=MAX_BYTES, guarded=guarded, **kwargs)
        except Exception as exc:  # noqa: BLE001 - the original may hold the URL or headers
            raise classify(exc) from None
        if (status == 429 or status >= 500) and attempt == 1:
            try:
                wait = float(answer_headers.get('Retry-After') or 0.5)
            except ValueError:
                wait = 0.5
            if 0 <= wait <= RETRY_AFTER_MAX_S:
                time.sleep(wait)
                continue
        break
    if not 200 <= status < 300:
        raise from_status(status, body.decode('utf-8', 'replace'))
    try:
        data = json.loads(body)
    except ValueError:
        raise ProviderError('bad_response') from None
    if not isinstance(data, dict):
        raise ProviderError('bad_response')
    return data
