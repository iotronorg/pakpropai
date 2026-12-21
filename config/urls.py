"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
# config/urls.py
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from apps.core.urls import api_urlpatterns as core_api_urlpatterns
from apps.core.views import metrics_view
from apps.organizations.theme_views import ThemeConfigView
from apps.properties.comparison_views import CompareNarrativeView, CompareView
from apps.properties.price_context_views import PriceContextView
from apps.properties.search_views import SearchParseView, SearchView
from apps.core.global_search import GlobalSearchView
from apps.moderation.views import ReportListingView
from apps.preferences.views import StopAlertsView
from apps.viewings.views import AvailabilityView, SlotListView
from drf_spectacular.views import SpectacularAPIView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('metrics/', metrics_view, name='prometheus-metrics'),
    path('public/', include('apps.campaigns.public_urls')),
    path('', include('apps.core.urls')),
    path('api/v1/', include([
        path('config/',        include('apps.config.urls')),
        path('auth/',          include('apps.users.urls')),
        path('organizations/', include('apps.organizations.urls')),
        path('leads/',        include('apps.leads.urls')),
        path('enquiries/',    include('apps.enquiries.urls')),
        path('moderation/',   include('apps.moderation.urls')),
        path('listing-reports/', ReportListingView.as_view(), name='report-listing'),
        path('me/',           include('apps.preferences.urls')),
        path('saved-search-stop/', StopAlertsView.as_view(), name='saved-search-stop'),
        path('viewings/',     include('apps.viewings.urls')),
        path('viewing-slots/', SlotListView.as_view(), name='viewing-slots'),
        path('availability/', AvailabilityView.as_view(), name='availability'),
        path('threads/',      include('apps.enquiries.thread_urls')),
        path('inbox/',        include('apps.whatsapp.inbox_urls')),               # FBG-005
        path('agents/',       include('apps.agents.urls')),
        path('deals/',        include('apps.escrow.urls')),
        path('payments/',     include('apps.payments.urls')),
        path('whatsapp/',     include('apps.whatsapp.urls')),
        path('properties/',   include('apps.properties.urls')),
        path('public/listings/', include('apps.properties.public_urls')),
        path('compare/',      CompareView.as_view(), name='listing-compare'),
        path('compare/narrative/', CompareNarrativeView.as_view(), name='listing-compare-narrative'),   # T-4030
        path('investment/',   include('apps.properties.investment_urls')),   # T-4010
        path('price-context/', PriceContextView.as_view(), name='price-context'),   # T-4020
        path('search/global/', GlobalSearchView.as_view(), name='global-search'),          # FBG-020
        path('search/parse/', SearchParseView.as_view(), name='listing-search-parse'),      # FBG-147
        path('search/',       SearchView.as_view(), name='listing-search'),
        path('locations/',    include('apps.locations.urls')),
        path('markets/',      include('apps.markets.urls')),          # FBG-004
        path('verification/', include('apps.verification.urls')),
        path('audit/',         include('apps.audit.urls')),
        path('reports/',       include('apps.reports.urls')),
        path('notifications/', include('apps.notifications.urls')),
        path('campaigns/',    include('apps.campaigns.urls')),
        path('billing/',      include('apps.billing.urls')),
        path('compliance/',    include('apps.compliance.urls')),
        path('observability/', include('apps.observability.urls')),
        path('ai/', include('apps.ai.urls')),
        path('conversations/', include('apps.conversations.urls')),
        path('pending-actions/', include('apps.ai.pending_urls')),
        path('provisioning/', include('apps.whatsapp.provisioning_urls')),
        path('security/',     include('apps.security.urls')),
        path('inventory/',    include('apps.inventory.urls')),
        path('sla/',          include('apps.resilience.urls')),
        path('voice/',        include('apps.voice.urls')),
        path('marketplace/',  include('apps.marketplace.urls')),
        path('external/',      include('apps.organizations.external_urls')),
        path('theme/',         ThemeConfigView.as_view(),  name='theme-config'),
        # OpenAPI 3.1 (ADR-016): staff only unless OPENAPI_SCHEMA_PUBLIC.
        path('schema/',        SpectacularAPIView.as_view(), name='openapi-schema'),
        *core_api_urlpatterns,
    ])),
]

if settings.DEBUG:
    import debug_toolbar
    urlpatterns = [path('__debug__/', include(debug_toolbar.urls))] + urlpatterns
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
# ADR-017: JSON error envelope for unrouted /api/ URLs and unhandled exceptions.
handler404 = 'apps.core.errors.page_not_found'
handler500 = 'apps.core.errors.server_error'
