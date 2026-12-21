import logging

from apps.core import outbound
from apps.inventory.adapters.base import ExternalPlatformAdapter, fetch_json, listings_in

logger = logging.getLogger(__name__)

_DEFAULT_FIELD_MAP = {
    'title':    'title',
    'price':    'price',
    'city':     'city',
    'location': 'location',
    'area_sqm': 'area_sqft',
}

_BASE_URL = 'https://api.bayut.com/v2'


class BayutAdapter(ExternalPlatformAdapter):

    def poll_listings(self, limit: int = 100) -> list:
        base = self.config.base_url or _BASE_URL
        data = fetch_json(
            f'{base}/listings', platform='bayut',
            headers={'Authorization': f'Bearer {self.config.api_key}'},
            params={'pageSize': limit},
        )
        return listings_in(data, 'data')

    def map_listing(self, raw: dict) -> dict:
        defaults = _DEFAULT_FIELD_MAP
        mappings = self.config.field_mappings if self.config.field_mappings else defaults
        return {internal: raw[ext] for internal, ext in mappings.items() if ext in raw}

    def push_update(self, property_id: str, delta: dict) -> bool:
        try:
            base = self.config.base_url or _BASE_URL
            resp = outbound.patch(
                f'{base}/listings/{property_id}',
                json=delta,
                headers={'Authorization': f'Bearer {self.config.api_key}'},
                timeout=15,
            )
            return resp.status_code in (200, 204)
        except Exception as exc:
            logger.warning('BayutAdapter.push_update failed: %s', exc)
            return False
