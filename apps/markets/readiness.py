"""
Is a market ready for staging / launch? (T-5016; owner 2026-11-30: 5 markets.)

``check_release --market AE`` adds these findings; FAIL = cannot work, WARN = works but not launch-ready.
"""
from __future__ import annotations

import datetime as dt
import importlib

from django.conf import settings
from django.utils import timezone

from apps.core.release_checks import FAIL, OK, WARN, Finding

MARKETS = ('PK', 'AE', 'GB', 'US', 'CA')


def market_findings(code: str) -> list[Finding]:
    from zoneinfo import ZoneInfo

    from apps.geo.models import PointOfInterest
    from apps.locations.models import Location

    from .fx import rates
    from .models import Market
    code, out = code.upper(), []

    def add(ok, level, what, message):
        out.append(Finding(OK if ok else level, f'market.{code}.{what}', message))

    m = Market.objects.filter(code=code).first()
    if m is None:
        return [Finding(FAIL, f'market.{code}.exists', f'No Market row for {code}.')]
    add(m.status != Market.Status.INACTIVE, FAIL, 'status', f'{code} is {m.status}.')
    try:
        ZoneInfo(m.timezone)
        add(True, FAIL, 'timezone', 'Time zone is valid.')
    except (ValueError, KeyError):
        add(False, FAIL, 'timezone', f'{code} time zone {m.timezone!r} is not an IANA zone.')
    cities = Location.objects.filter(market_id=code, level='city', is_active=True).count()
    add(cities > 0, FAIL, 'places', f'{cities} cities seeded (search needs places).')
    add(bool(m.listing_schema), WARN, 'listing_schema', 'Listing attribute schema is set.' if m.listing_schema
        else 'No listing attribute schema: market-specific fields are not validated.')
    if m.default_currency != 'USD':
        have = m.default_currency in rates([m.default_currency]).per_usd
        add(have, WARN, 'fx', f'Recent FX rate for {m.default_currency}.' if have else
            f'No recent FX rate for {m.default_currency}: converted prices are not shown.')
    try:
        pack = importlib.import_module(f'apps.markets.{code.lower()}.knowledge')
        due = getattr(pack, 'REVIEW_BY', '')
        fresh = bool(due) and dt.date.fromisoformat(due) >= timezone.localdate()
        add(fresh and bool(getattr(pack, 'REVIEWER', '')), WARN, 'pack',
            'Market pack reviewed and in date.' if fresh and getattr(pack, 'REVIEWER', '') else
            'Market pack needs a content owner review (KI-137).')
    except ImportError:
        add(False, FAIL, 'pack', f'No market pack for {code}.')
    if code in {c.upper() for c in settings.STRIPE_MARKETS}:
        from apps.config.services import SystemConfigService
        cur = m.default_currency.lower()
        missing = [p for p in ('basic', 'professional', 'enterprise')
                   if not (SystemConfigService.get(f'stripe_price_{p}_{cur}')
                           or (cur == 'usd' and SystemConfigService.get(f'stripe_price_{p}')))]
        add(not missing, WARN, 'stripe_prices', 'Stripe prices set.' if not missing else
            f'No Stripe {m.default_currency} price for: {", ".join(missing)}.')
    if code == 'AE':
        on = 'AE' in {c.upper() for c in settings.LICENCE_REQUIRED_MARKETS}
        add(on, WARN, 'licences', 'Permit/BRN/ORN required to publish.' if on else
            'LICENCE_REQUIRED_MARKETS does not include AE: listings publish without permit/BRN/ORN.')
        add('ar' in (m.languages or []), WARN, 'arabic', 'Arabic is a market language.')
    pois = PointOfInterest.objects.filter(market_id=code).exists()
    add(pois, WARN, 'poi', 'Points of interest imported.' if pois else
        'No OSM points of interest: "near a school" requests are reported as no data.')
    return out
