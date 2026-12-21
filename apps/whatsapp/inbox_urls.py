from django.urls import path

from . import inbox_views as V

urlpatterns = [
    path('', V.InboxView.as_view(), name='inbox'),
    path('whatsapp/<uuid:pk>/', V.InboxConversationView.as_view(), name='inbox-conversation'),
    path('whatsapp/<uuid:pk>/read/', V.InboxReadView.as_view(), name='inbox-read'),
    path('whatsapp/<uuid:pk>/presence/', V.InboxPresenceView.as_view(), name='inbox-presence'),
]
