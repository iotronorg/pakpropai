"""
Load-test settings (T-6020): production settings with the per-client rate limits lifted, so one
k6 host measures the application rather than DRF's throttles. Everything else is ``prod``.

Never for a public deployment: refuses ENVIRONMENT=production.
"""
from django.core.exceptions import ImproperlyConfigured

from .prod import *  # noqa: F401,F403
from .prod import ENVIRONMENT, REST_FRAMEWORK

if (ENVIRONMENT or '').lower() == 'production':
    raise ImproperlyConfigured('config.settings.loadtest lifts rate limits; it must not run in production.')

REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    'DEFAULT_THROTTLE_RATES': {k: '1000000/min' for k in REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']},
}
