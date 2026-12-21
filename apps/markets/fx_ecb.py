"""
Daily FX rates from the European Central Bank (KI-081, T-5104; owner decision 2026-11-30).

The ECB publishes euro reference rates for about 30 currencies once a working day (around
16:00 CET). We store them as units per 1 USD (``FxRate``), like the manual import:

* currencies the ECB lists (USD, GBP, CAD, ...): ``rate_per_eur / usd_per_eur``;
* AED: the central-bank peg, 3.6725 per USD (fixed since 1997), source "AED peg";
* PKR and any other currency the ECB does not list: not derivable. Rates entered in the admin or
  with ``import_fx_rates`` keep working; ``check_release`` warns when a launch currency has none.

Conversions are approximate display aids only (T-2041): prices are never stored converted.
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal, InvalidOperation

import requests
from django.db import transaction

logger = logging.getLogger(__name__)

ECB_URL = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
MAX_BYTES = 200_000
PEGS = {'AED': Decimal('3.6725')}                  # units per 1 USD
SOURCE = 'ECB reference rate'


class FxImportError(RuntimeError):
    pass


def parse(xml: bytes) -> tuple[date, dict[str, Decimal]]:
    """``(day, {currency: per_eur})`` from the ECB daily file."""
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False)
    try:
        root = etree.fromstring(xml, parser=parser)  # nosec B320 - entities, DTDs and network are off
    except etree.XMLSyntaxError as exc:
        raise FxImportError(f'ECB file is not valid XML ({exc.__class__.__name__})') from None
    day, rates = None, {}
    for el in root.iter():
        if not isinstance(el.tag, str) or not el.tag.endswith('Cube'):
            continue
        if el.get('time'):
            day = date.fromisoformat(el.get('time'))
        if el.get('currency') and el.get('rate'):
            try:
                rates[el.get('currency').upper()] = Decimal(el.get('rate'))
            except InvalidOperation:
                continue
    if day is None or 'USD' not in rates:
        raise FxImportError('ECB file has no date or no USD rate')
    return day, rates


def per_usd(per_eur: dict[str, Decimal]) -> dict[str, Decimal]:
    usd = per_eur['USD']
    out = {code: (rate / usd).quantize(Decimal('0.00000001')) for code, rate in per_eur.items() if rate > 0}
    out['EUR'] = (Decimal(1) / usd).quantize(Decimal('0.00000001'))
    out.pop('USD', None)
    return out


def fetch(url: str = ECB_URL) -> bytes:
    try:
        r = requests.get(url, timeout=15, stream=True)
        r.raise_for_status()
        body = r.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as exc:
        raise FxImportError(f'ECB download failed ({exc.__class__.__name__})') from None
    if len(body) > MAX_BYTES:
        raise FxImportError('ECB file is unexpectedly large')
    return body


def store(day: date, rates_per_usd: dict[str, Decimal]) -> int:
    from .models import FxRate
    rows = {**{c: (v, SOURCE) for c, v in rates_per_usd.items()}, **{c: (v, f'{c} peg to USD') for c, v in PEGS.items()}}
    with transaction.atomic():
        for code, (value, source) in rows.items():
            FxRate.objects.update_or_create(currency=code, as_of=day, defaults={'per_usd': value, 'source': source})
    return len(rows)


def import_ecb(url: str = ECB_URL) -> dict:
    day, per_eur = parse(fetch(url))
    n = store(day, per_usd(per_eur))
    logger.info('fx.ecb stored=%s as_of=%s', n, day)
    return {'as_of': day.isoformat(), 'stored': n}
