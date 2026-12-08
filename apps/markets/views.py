"""
Market configuration read API (FBG-004).

``GET markets/`` and ``GET markets/{code}/`` (public, cacheable for an hour): what the web app
needs to render listings and forms of a market without hard-coding: currencies, languages, area
units, time zone, number grouping, rent conventions (T-5015), the listing attribute schema
(T-1070e), licence requirements (T-5014), disclaimers and the phone dial code.
"""
from __future__ import annotations

from django.utils.cache import patch_cache_control
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

CACHE_SECONDS = 3600
AI_DISCLAIMER = ('Replies are written by an AI assistant and may contain mistakes. '
                 'Check important details with the agent before you decide.')


def _dial_code(code: str) -> str | None:
    from .phone import _DIAL_CODES
    return next((f'+{prefix}' for prefix, cc in _DIAL_CODES.items() if cc == code), None)


def _licence(code: str) -> dict:
    from .licensing import RULES, required
    rules = RULES.get(code, {})
    fields = {'permit': 'attributes.rera_permit_number', 'agent': 'agent.license_number',
              'org': 'organization.license_number'}
    return {
        'required_for_publish': required(code),
        'fields': [{'kind': kind, 'field': fields[kind], 'label': rule.label, 'pattern': rule.pattern,
                    'example': rule.example} for kind, rule in rules.items()],
    }


def market_payload(info) -> dict:
    from apps.properties.investment import DISCLAIMER as INVESTMENT
    from apps.properties.price_context import disclaimer as price_context
    from .registry import MARKET_REGISTRY
    cfg = MARKET_REGISTRY.get(info.code)
    rent_period = info.settings.get('rent_period') or (cfg.rent_period if cfg else 'month')
    return {
        'code': info.code, 'name': info.name, 'status': info.status,
        'default_currency': info.default_currency,
        'currencies': list(info.currencies) or [info.default_currency],
        'currency_symbol': info.currency_symbol,
        'languages': list(info.languages), 'default_language': info.default_language,
        'area_units': list(info.area_units), 'default_area_unit': info.default_area_unit,
        'time_zones': [info.timezone],
        'number_format': {'grouping': 'lakh_crore' if info.code == 'PK' else 'standard',
                          'price_words': info.price_format},
        'rent_period': rent_period, 'rent_cheques': info.code == 'AE',
        'listing_schema': info.listing_schema or {},
        'licence': _licence(info.code),
        'disclaimers': {'price_context': price_context(info.name), 'investment': INVESTMENT,
                        'ai': AI_DISCLAIMER},
        'phone': {'country_code': _dial_code(info.code)},
    }


# Response shape of ``market_payload``, for the OpenAPI schema only (FBG-112).
MARKET = inline_serializer('Market', {
    'code': s.CharField(), 'name': s.CharField(), 'status': s.CharField(),
    'default_currency': s.CharField(), 'currencies': s.ListField(child=s.CharField()),
    'currency_symbol': s.CharField(), 'languages': s.ListField(child=s.CharField()),
    'default_language': s.CharField(), 'area_units': s.ListField(child=s.CharField()),
    'default_area_unit': s.CharField(), 'time_zones': s.ListField(child=s.CharField()),
    'number_format': inline_serializer('MarketNumberFormat', {
        'grouping': s.ChoiceField(choices=['lakh_crore', 'standard']), 'price_words': s.CharField()}),
    'rent_period': s.CharField(), 'rent_cheques': s.BooleanField(),
    'listing_schema': s.JSONField(help_text='Listing attribute schema (T-1070e)'),
    'licence': inline_serializer('MarketLicence', {
        'required_for_publish': s.BooleanField(),
        'fields': inline_serializer('MarketLicenceField', {
            'kind': s.ChoiceField(choices=['permit', 'agent', 'org']), 'field': s.CharField(),
            'label': s.CharField(), 'pattern': s.CharField(), 'example': s.CharField()}, many=True)}),
    'disclaimers': inline_serializer('MarketDisclaimers', {
        'price_context': s.CharField(), 'investment': s.CharField(), 'ai': s.CharField()}),
    'phone': inline_serializer('MarketPhone', {'country_code': s.CharField(allow_null=True)}),
})
MARKETS = inline_serializer('MarketList', {'count': s.IntegerField(), 'results': type(MARKET)(many=True)})


def _codes() -> list[str]:
    from .models import Market
    from .registry import MARKET_REGISTRY
    rows = list(Market.objects.exclude(status='inactive').values_list('code', flat=True))
    return sorted(set(rows) | (set(MARKET_REGISTRY) if not rows else set()))


def _cached(response):
    patch_cache_control(response, public=True, max_age=CACHE_SECONDS)
    return response


class MarketListView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(operation_id='markets_list', auth=[],
                   responses={200: MARKETS}, description='Every market that is not inactive (FBG-004)')
    def get(self, request):
        from .services import get_market
        rows = [market_payload(info) for info in (get_market(code) for code in _codes()) if info is not None]
        return _cached(Response({'count': len(rows), 'results': rows}))


class MarketDetailView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(operation_id='markets_retrieve', auth=[],
                   description='One market (FBG-004)', responses={200: MARKET,
                              404: OpenApiResponse(description='Unknown market')})
    def get(self, request, code):
        from apps.core.errors import ApiError
        from .services import get_market
        code = (code or '').upper()
        info = get_market(code) if len(code) == 2 and code.isalpha() else None
        if info is None:
            raise ApiError('Unknown market.', 'markets.not_found', 404)
        return _cached(Response(market_payload(info)))
