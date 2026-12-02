import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from apps.core.ws_origin import WebAppOriginValidator   # FBG-028: API hosts + web-app origins
from apps.whatsapp.middleware import JWTAuthMiddleware
from apps.whatsapp import routing as wa_routing
from apps.voice import routing as voice_routing

application = ProtocolTypeRouter({
    "http": get_asgi_application(),
    "websocket": WebAppOriginValidator(
        JWTAuthMiddleware(
            URLRouter(
                wa_routing.websocket_urlpatterns +
                voice_routing.websocket_urlpatterns
            )
        )
    ),
})
