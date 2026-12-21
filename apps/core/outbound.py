"""
HTTP to addresses an organization typed in (KI-161).

A portal's address (``ExternalPlatformConnection.base_url``) is organization input that our servers then
call. Without a check it can name the cloud metadata service, Redis or another internal service. These
helpers are ``requests`` with one difference: the peer address is checked on the open socket, before
anything is sent. That also covers redirects and a name that resolves differently the second time.

Use them for any URL a customer supplies. Operator-configured URLs use ``requests`` directly.
"""
import ipaddress
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

_NAT64 = ipaddress.ip_network('64:ff9b::/96')


class BlockedAddress(ValueError):
    """The address is not on the public internet. Not an ``OSError``: urllib3 would wrap or retry that."""


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value.split('%', 1)[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


def is_public_url(url: str) -> bool:
    """Cheap check for a form, without DNS: http(s), and not an internal name or address literal.
    A public-looking name can still point inside; the socket check decides."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').rstrip('.')
    except ValueError:
        return False
    if parts.scheme not in ('http', 'https') or not host:
        return False
    try:
        return is_public_ip(host)
    except ValueError:
        return '.' in host and not host.endswith(('.localhost', '.local', '.internal'))


class _PublicPeer:
    def _new_conn(self):
        sock = super()._new_conn()
        if not is_public_ip(sock.getpeername()[0]):
            sock.close()
            raise BlockedAddress('The address is not public.')
        return sock


class _Http(_PublicPeer, HTTPConnection):
    pass


class _Https(_PublicPeer, HTTPSConnection):
    pass


class _HttpPool(HTTPConnectionPool):
    ConnectionCls = _Http


class _HttpsPool(HTTPSConnectionPool):
    ConnectionCls = _Https


class _PublicOnlyAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {'http': _HttpPool, 'https': _HttpsPool}


def _request(method: str, url: str, **kwargs):
    kwargs.setdefault('timeout', 15)
    with requests.Session() as session:
        session.trust_env = False          # through a proxy the peer would be the proxy, not the target
        session.mount('http://', _PublicOnlyAdapter())
        session.mount('https://', _PublicOnlyAdapter())
        return session.request(method, url, **kwargs)


def get(url: str, **kwargs):
    return _request('GET', url, **kwargs)


def post(url: str, **kwargs):
    return _request('POST', url, **kwargs)


def put(url: str, **kwargs):
    return _request('PUT', url, **kwargs)


def patch(url: str, **kwargs):
    return _request('PATCH', url, **kwargs)


# ── Bounded requests (organization AI providers, ADR-115) ─────────────────────

class ResponseTooLarge(ValueError):
    """The answer is longer than the caller accepts, or arrives too slowly."""


def bounded(method: str, url: str, *, timeout: float, max_bytes: int, guarded: bool = True, **kwargs):
    """
    ``(status, body, headers)`` of one request. Redirects are never followed (credentials travel in headers
    that ``requests`` does not strip), the body is read up to ``max_bytes``, and ``timeout`` also limits the
    whole read, so a slow answer cannot hold a worker. ``guarded=False`` is only for hosts the operator
    allow-listed.
    """
    import time
    deadline = time.monotonic() + timeout
    with requests.Session() as session:
        session.trust_env = False
        if guarded:
            session.mount('http://', _PublicOnlyAdapter())
            session.mount('https://', _PublicOnlyAdapter())
        with session.request(method, url, timeout=(min(timeout, 10), timeout), allow_redirects=False, stream=True,
                             **kwargs) as response:
            body = bytearray()
            while chunk := response.raw.read1(65536, decode_content=True):
                body += chunk
                if len(body) > max_bytes or time.monotonic() > deadline:
                    raise ResponseTooLarge('The answer was too large or too slow.')
            return response.status_code, bytes(body), response.headers
