import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import requests

from apps.core import outbound

logger = logging.getLogger(__name__)


class PortalError(Exception):
    """
    A partner portal refused a request or could not be read (KI-149).

    ``reason`` is one of ``REASONS``; the message is a fixed English sentence. Neither carries the
    request URL or the exception text, because several portals take the API key in the query string.
    """

    REASONS = {
        'auth': 'The platform refused the key.',
        'not_found': 'The platform address was not found.',
        'rejected': 'The platform rejected the request.',
        'unreachable': 'The platform could not be reached.',
        'bad_response': 'The platform answered something that is not a listing feed.',
    }

    def __init__(self, reason: str, http_status: int | None = None):
        if reason not in self.REASONS:
            reason = 'bad_response'
        self.reason = reason
        self.http_status = http_status
        super().__init__(self.REASONS[reason])

    @property
    def code(self) -> str:
        return f'inventory.portal_{self.reason}'

    @property
    def retryable(self) -> bool:
        """Worth retrying later: the portal was down or busy, not refusing this connection."""
        return self.reason == 'unreachable'


def fetch_json(url: str, *, platform: str, **kwargs):
    """
    GET ``url`` and return its JSON body, or raise ``PortalError``. Logs the platform, reason and
    HTTP status only.
    """
    kwargs.setdefault('timeout', 15)
    try:
        resp = outbound.get(url, **kwargs)
    except outbound.BlockedAddress:
        # KI-161: an internal address. Says no more than a wrong address does.
        logger.warning('%s poll refused: the address is not public', platform)
        raise PortalError('not_found') from None
    except requests.RequestException as exc:
        logger.warning('%s poll failed: unreachable (%s)', platform, type(exc).__name__)
        raise PortalError('unreachable') from None
    code = resp.status_code
    if code >= 400:
        if code in (401, 403):
            reason = 'auth'
        elif code in (404, 410):
            reason = 'not_found'
        elif code == 429 or code >= 500:
            reason = 'unreachable'
        else:
            reason = 'rejected'
        logger.warning('%s poll failed: %s (HTTP %s)', platform, reason, code)
        raise PortalError(reason, http_status=code)
    try:
        return resp.json()
    except ValueError:
        logger.warning('%s poll failed: bad_response (not JSON, HTTP %s)', platform, code)
        raise PortalError('bad_response', http_status=code) from None


def listings_in(data, *keys: str) -> list:
    """
    The listing list in a feed body: the body itself if it is a list, else the first of ``keys`` it
    has. A body with none of them is an empty account (``[]``); a body of another shape, or a key
    holding something other than a list, raises ``PortalError('bad_response')``.
    """
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        raise PortalError('bad_response')
    for key in keys:
        if key in data:
            value = data[key]
            if value is None:
                return []
            if not isinstance(value, list):
                raise PortalError('bad_response')
            return value
    return []


@dataclass
class AdapterConfig:
    platform: str
    base_url: str
    api_key: str
    api_secret: str
    refresh_interval_mins: int = 15
    field_mappings: dict = field(default_factory=dict)


@dataclass
class SyncResult:
    platform: str
    synced: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list = field(default_factory=list)


class ExternalPlatformAdapter(ABC):

    def __init__(self, config: AdapterConfig):
        self.config = config

    @abstractmethod
    def poll_listings(self, limit: int = 100) -> list:
        """Fetch listings from the external platform. Raises ``PortalError`` when the platform refuses or
        cannot be read, so a bad key is never mistaken for an empty account (KI-149)."""

    @abstractmethod
    def map_listing(self, raw: dict) -> dict:
        """Map platform-specific listing dict to Property field names."""

    @abstractmethod
    def push_update(self, property_id: str, delta: dict) -> bool:
        """Push a property update to the external platform. Returns True on success."""

    def _apply_field_mappings(self, raw: dict, defaults: dict) -> dict:
        mappings = self.config.field_mappings if self.config.field_mappings else defaults
        result = {}
        for internal_field, external_field in mappings.items():
            if external_field in raw:
                result[internal_field] = raw[external_field]
        return result
