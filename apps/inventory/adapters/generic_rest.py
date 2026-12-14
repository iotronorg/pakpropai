import logging

from apps.core import outbound
from apps.inventory.adapters.base import ExternalPlatformAdapter, fetch_json, listings_in

logger = logging.getLogger(__name__)


class GenericRestAdapter(ExternalPlatformAdapter):
    """
    Configurable adapter for any REST platform.
    Requires connection.field_mappings to define the mapping.
    """

    def poll_listings(self, limit: int = 100) -> list:
        data = fetch_json(
            f'{self.config.base_url}/listings', platform=self.config.platform or 'custom',
            headers={'Authorization': f'Bearer {self.config.api_key}'},
            params={'limit': limit},
        )
        return listings_in(data, 'results', 'data', 'items')

    def map_listing(self, raw: dict) -> dict:
        if not self.config.field_mappings:
            return raw
        return {internal: raw[ext] for internal, ext in self.config.field_mappings.items() if ext in raw}

    def push_update(self, property_id: str, delta: dict) -> bool:
        try:
            resp = outbound.patch(
                f'{self.config.base_url}/listings/{property_id}',
                json=delta,
                headers={'Authorization': f'Bearer {self.config.api_key}'},
                timeout=15,
            )
            return resp.status_code in (200, 204)
        except Exception as exc:
            logger.warning('GenericRestAdapter.push_update failed: %s', exc)
            return False
