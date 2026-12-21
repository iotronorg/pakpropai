from django.urls import path
from . import views

urlpatterns = [
    path('',                                    views.AuditListView.as_view(),      name='audit-list'),
    path('download/<int:audit_id>/',            views.AuditPdfDownloadView.as_view(), name='audit-download'),
    path('benchmarks/',                         views.BenchmarkListView.as_view(),  name='benchmark-list'),
    path('benchmarks/<int:benchmark_id>/',      views.BenchmarkDetailView.as_view(), name='benchmark-detail'),
]
