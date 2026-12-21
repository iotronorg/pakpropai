from django.urls import path

from .views import MarketDetailView, MarketListView

urlpatterns = [
    path('', MarketListView.as_view(), name='market-list'),
    path('<str:code>/', MarketDetailView.as_view(), name='market-detail'),
]
