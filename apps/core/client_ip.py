"""The client's address, the same way for every rate limit, block, audit row and session (QA-BE-036).

``X-Forwarded-For`` is a list the client starts and each proxy appends to, so only the entries our own
proxies added can be believed: with ``NUM_PROXIES`` = n, the n-th entry from the right. The leftmost
entry, which this code used to read, is whatever the client sent. ``NUM_PROXIES`` = 0 (development,
tests, no proxy) uses the socket address. DRF's throttles read the same setting (``BaseThrottle.get_ident``).
"""
from rest_framework.settings import api_settings


def client_ip(request) -> str:
    meta = getattr(request, 'META', {})
    remote = meta.get('REMOTE_ADDR', '') or ''
    num_proxies = api_settings.NUM_PROXIES or 0
    xff = meta.get('HTTP_X_FORWARDED_FOR', '')
    if num_proxies <= 0 or not xff:
        return remote
    hops = [h.strip() for h in xff.split(',') if h.strip()]
    if not hops:
        return remote
    return hops[-min(num_proxies, len(hops))]
