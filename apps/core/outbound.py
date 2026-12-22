"""
HTTP to addresses an organization typed in (KI-161).

A portal's address (``ExternalPlatformConnection.base_url``) is organization input that our servers then
call. Without a check it can name the cloud metadata service, Redis or another internal service. These
helpers are ``requests`` with one difference: the peer address is checked on the open socket, before
anything is sent. That also covers redirects and a name that resolves differently the second time.

Use them for any URL a customer supplies. Operator-configured URLs use ``requests`` directly.
"""
import ipaddress
import os
import socket
import threading
from contextlib import contextmanager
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


# ── Wall-clock limit (QA-BE-045) ──────────────────────────────────────────────
# ``requests`` applies its timeout to each socket read, so a server that sends one header byte now and then
# holds the caller for as long as it likes. The watchdog shuts the connection down at the deadline, whatever
# the exchange is doing. It works on a duplicate descriptor: TLS takes over the original one.

_local = threading.local()


class _Watchdog:
    def __init__(self, seconds: float):
        self.expired, self._socks, self._lock = False, [], threading.Lock()
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True

    def watch(self, sock) -> None:
        with self._lock:
            if self.expired:
                sock.close()
                raise requests.Timeout('The deadline passed.')
            self._socks.append(socket.socket(fileno=os.dup(sock.fileno())))

    def _fire(self) -> None:
        with self._lock:
            self.expired = True
            for s in self._socks:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass                    # already closed

    def close(self) -> None:
        self._timer.cancel()
        with self._lock:
            for s in self._socks:
                s.close()
            self._socks.clear()


@contextmanager
def _deadline(seconds: float):
    """Everything inside ends within ``seconds``; an exchange cut off by it is a ``requests.Timeout``."""
    dog, outer = _Watchdog(seconds), getattr(_local, 'dog', None)
    _local.dog = dog
    dog._timer.start()
    try:
        yield
    except Exception:
        if dog.expired:
            raise requests.Timeout('The server took too long.') from None
        raise
    finally:
        _local.dog = outer
        dog.close()
    if dog.expired:                         # a cut-off answer can look like a short, complete one
        raise requests.Timeout('The server took too long.')


class _Watched:
    def _new_conn(self):
        sock = super()._new_conn()
        dog = getattr(_local, 'dog', None)
        if dog is not None:
            dog.watch(sock)
        return sock


class _PublicPeer(_Watched):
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


class _AnyHttp(_Watched, HTTPConnection):
    pass


class _AnyHttps(_Watched, HTTPSConnection):
    pass


class _AnyHttpPool(HTTPConnectionPool):
    ConnectionCls = _AnyHttp


class _AnyHttpsPool(HTTPSConnectionPool):
    ConnectionCls = _AnyHttps


class _PublicOnlyAdapter(HTTPAdapter):
    pools = {'http': _HttpPool, 'https': _HttpsPool}

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = self.pools


class _AnyAddressAdapter(_PublicOnlyAdapter):
    """Only for hosts the operator allow-listed: no address check, the same wall-clock limit."""
    pools = {'http': _AnyHttpPool, 'https': _AnyHttpsPool}


def _session(guarded: bool = True):
    session = requests.Session()
    session.trust_env = False              # through a proxy the peer would be the proxy, not the target
    adapter = _PublicOnlyAdapter if guarded else _AnyAddressAdapter
    session.mount('http://', adapter())
    session.mount('https://', adapter())
    return session


DEADLINE_S = 60                            # one portal call, redirects included
MAX_BYTES = 50 * 1024 * 1024


def _request(method: str, url: str, **kwargs):
    kwargs.setdefault('timeout', 15)
    with _deadline(kwargs.pop('deadline', DEADLINE_S)), _session() as session:
        response = session.request(method, url, stream=True, **kwargs)
        body = bytearray()
        for chunk in response.iter_content(65536):
            body += chunk
            if len(body) > MAX_BYTES:
                response.close()
                raise ResponseTooLarge('The answer was too large.')
        response._content = bytes(body)     # what ``requests`` itself does without ``stream``
        return response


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
    """The answer is longer than the caller accepts."""


def bounded(method: str, url: str, *, timeout: float, max_bytes: int, guarded: bool = True, **kwargs):
    """
    ``(status, body, headers)`` of one request. Redirects are never followed (credentials travel in headers
    that ``requests`` does not strip), the body is read up to ``max_bytes``, and the whole exchange (connecting,
    headers, body) ends within ``timeout``, so a slow server cannot hold a worker. ``guarded=False`` is only
    for hosts the operator allow-listed.
    """
    with _deadline(timeout), _session(guarded) as session:
        with session.request(method, url, timeout=(min(timeout, 10), timeout), allow_redirects=False, stream=True,
                             **kwargs) as response:
            body = bytearray()
            while chunk := response.raw.read1(65536, decode_content=True):
                body += chunk
                if len(body) > max_bytes:
                    raise ResponseTooLarge('The answer was too large.')
            return response.status_code, bytes(body), response.headers
