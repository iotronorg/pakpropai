"""scripts/qa/api_fuzz.sh only: the e2e settings without rate limits, so 429s do not hide 500s."""
from config.settings.e2e import *  # noqa
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {k: '100000/min' for k in REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']}
