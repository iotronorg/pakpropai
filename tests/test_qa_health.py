"""QA-BE-044 (QA engagement 2026-12-16, resilience drill): /health/ with Redis down, and frequent probes.

With Redis stopped the endpoint answered a bare 500 from DRF's anonymous throttle (which reads the cache before
the view runs), never its own 503 naming Redis; and the 30/min anonymous limit would turn a load balancer's or
several probes' polling from one address into 429 = "instance down".
"""
from unittest.mock import MagicMock, patch

import redis
from django.test import TestCase, override_settings
from rest_framework.throttling import SimpleRateThrottle

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


def _down():
    err = redis.exceptions.ConnectionError('Error 111 connecting to redis:6379. Connection refused.')
    return MagicMock(get=MagicMock(side_effect=err), set=MagicMock(side_effect=err),
                     add=MagicMock(side_effect=err), get_many=MagicMock(side_effect=err))


@override_settings(CACHES=_LOCMEM, DEBUG=False)
class HealthWithRedisDownTest(TestCase):
    def test_reports_redis_down_instead_of_crashing(self):
        broken = _down()
        with patch.object(SimpleRateThrottle, 'cache', broken), patch('apps.core.views.cache', broken):
            r = self.client.get('/health/', REMOTE_ADDR='81.2.69.10')
        self.assertEqual(r.status_code, 503, r.content)
        body = r.json()
        self.assertEqual(body['status'], 'degraded')
        self.assertEqual(body['checks']['redis'], {'status': 'error', 'detail': 'ConnectionError'})
        self.assertEqual(body['checks']['celery_broker']['status'], 'error')

    def test_other_endpoints_still_refuse_without_redis(self):
        """Fail-open is for the health check only: the API's own limits still need Redis."""
        with patch.object(SimpleRateThrottle, 'cache', _down()), self.assertRaises(redis.exceptions.ConnectionError):
            self.client.get('/api/v1/markets/', REMOTE_ADDR='81.2.69.10')


@override_settings(CACHES=_LOCMEM)
class HealthProbeRateTest(TestCase):
    def test_probes_every_second_are_not_throttled(self):
        codes = {self.client.get('/health/', REMOTE_ADDR='81.2.69.11').status_code for _ in range(61)}
        self.assertNotIn(429, codes)

    def test_health_still_has_a_limit(self):
        from django.core.cache import cache
        from apps.core.throttles import HealthThrottle
        cache.clear()
        with patch.object(HealthThrottle, 'get_rate', return_value='3/min'):
            codes = [self.client.get('/health/', REMOTE_ADDR='81.2.69.12').status_code for _ in range(4)]
        self.assertEqual(codes[-1], 429)
