"""
WebSocket origin check (FBG-028).

``AllowedHostsOriginValidator`` only accepts origins on the API's own hosts, so a web app on
``app.<domain>`` could not open ``/ws/`` on ``api.<domain>``. The web-app origins (CORS list:
``FRONTEND_URL`` and ``ALLOWED_FRONTEND_ORIGINS`` in production) are accepted as well.
"""
from channels.security.websocket import OriginValidator
from django.conf import settings


def allowed_ws_origins() -> list[str]:
    hosts = list(settings.ALLOWED_HOSTS or [])
    if settings.DEBUG and not hosts:
        hosts = ['localhost', '127.0.0.1', '[::1]']
    origins = [o for o in (getattr(settings, 'CORS_ALLOWED_ORIGINS', None) or []) if o]
    return list(dict.fromkeys(hosts + origins))


def WebAppOriginValidator(application):
    return OriginValidator(application, allowed_ws_origins())
