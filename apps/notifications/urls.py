from django.urls import path
from .views import MarkReadView, NotificationListView, PushDeviceView

urlpatterns = [
    path('',           NotificationListView.as_view(), name='notification-list'),
    path('mark-read/', MarkReadView.as_view(),          name='notification-mark-read'),
    path('devices/',   PushDeviceView.as_view(),        name='notification-push-devices'),   # T-4100
]
