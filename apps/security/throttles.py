from rest_framework.throttling import BaseThrottle
from rest_framework.exceptions import Throttled


class BlockedIPThrottle(BaseThrottle):

    def get_client_ip(self, request) -> str:
        from apps.core.client_ip import client_ip          # QA-BE-036: not the client-supplied leftmost entry
        return client_ip(request)

    def allow_request(self, request, view) -> bool:
        ip = self.get_client_ip(request)
        if not ip:
            return True
        from apps.security.rate_limiter import ConsecutiveAuthFailureLimiter
        if ConsecutiveAuthFailureLimiter.is_blocked(ip):
            self.ip = ip
            return False
        return True

    def wait(self):
        from apps.security.rate_limiter import BLOCK_TTL_SECONDS
        return float(BLOCK_TTL_SECONDS)

    def throttle_failure(self):
        raise Throttled(detail='IP temporarily blocked due to repeated authentication failures.')
