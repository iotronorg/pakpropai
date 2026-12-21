"""
OpenStreetMap points of interest: import, "near" filter and nearby facts (T-4080, owner 2026-11-30).

* Import: Overpass API per configured area (``OSM_POI_AREAS`` = {"AE": ["24.9,54.9,25.4,55.6"]}),
  weekly by Celery beat, or a saved Overpass JSON file (``manage.py import_osm_pois``).
  Rows not seen for ``OSM_POI_STALE_DAYS`` are removed.
* Search: a listing is "near" a kind when its *public* point (snapped, ADR-024) is within the
  radius of one. The public point is about 1 km coarse, so radii start at 1 km and answers say
  "about".
* Data © OpenStreetMap contributors, ODbL: every answer that uses it carries ``ATTRIBUTION``.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, FloatField, OuterRef, Value
from django.db.models.functions import ASin, Cast, Cos, Power, Radians, Sin, Sqrt
from django.utils import timezone

from .models import ATTRIBUTION, PointOfInterest

logger = logging.getLogger(__name__)
K = PointOfInterest.Kind
EARTH_KM = 6371.0088
MIN_RADIUS_M, MAX_RADIUS_M, DEFAULT_RADIUS_M = 1000, 5000, 1500
NEARBY_KM = 3.0
MAX_BYTES = 50_000_000

# Overpass filters per kind (``nwr`` + ``out center`` gives every element a point).
QUERIES = {
    K.SCHOOL: ['["amenity"="school"]'],
    K.HOSPITAL: ['["amenity"="hospital"]'],
    K.METRO: ['["railway"="station"]["station"="subway"]', '["public_transport"="station"]["subway"="yes"]'],
    K.TRAIN_STATION: ['["railway"="station"]["station"!="subway"]["subway"!="yes"]'],
    K.BUS_STOP: ['["highway"="bus_stop"]'],
    K.MOSQUE: ['["amenity"="place_of_worship"]["religion"="muslim"]'],
    K.PARK: ['["leisure"="park"]["name"]'],
    K.MALL: ['["shop"="mall"]'],
    K.SUPERMARKET: ['["shop"="supermarket"]'],
    K.AIRPORT: ['["aeroway"="aerodrome"]["iata"]'],
}

# Words in requests → kind (English, Roman Urdu, Urdu, folded Arabic).
WORDS = {
    K.SCHOOL: ('school', 'schools', 'اسکول', 'سکول', 'مدرسه', 'مدارس'),
    K.HOSPITAL: ('hospital', 'ہسپتال', 'اسپتال', 'مستشفي'),
    K.METRO: ('metro', 'public transport', 'public transportation', 'میٹرو', 'مترو', 'مواصلات'),
    K.TRAIN_STATION: ('station', 'اسٹیشن', 'محطه'),
    K.BUS_STOP: ('bus', 'bus stop', 'باص', 'حافله'),
    K.MOSQUE: ('mosque', 'masjid', 'مسجد', 'جامع'),
    K.PARK: ('park', 'پارک', 'حديقه'),
    K.MALL: ('mall', 'مال', 'مول'),
    K.SUPERMARKET: ('market', 'مارکیٹ', 'سوق'),
    K.AIRPORT: ('airport', 'ایئرپورٹ', 'مطار'),
}


def kind_in(text: str) -> str | None:
    """The kind a proximity phrase is about ('near a school' → 'school'). WORDS order is the priority."""
    import re
    low = (text or '').lower()
    for kind, words in WORDS.items():
        for w in words:
            if (re.search(rf'\b{re.escape(w)}s?\b', low) if w.isascii() else w in low):
                return kind
    return None


def has_data(market: str, kind: str) -> bool:
    return PointOfInterest.objects.filter(market_id=(market or '').upper(), kind=kind).exists()


# ── Import ───────────────────────────────────────────────────────────────────

def overpass_query(bbox: str, kinds=None) -> str:
    s, w, n, e = (float(x) for x in bbox.split(','))
    if not (-90 <= s < n <= 90 and -180 <= w < e <= 180):
        raise ValueError('bbox must be south,west,north,east')
    parts = [f'nwr{f}({s},{w},{n},{e});' for kind in (kinds or QUERIES) for f in QUERIES[kind]]
    return f'[out:json][timeout:180];({"".join(parts)});out center tags;'


def classify(tags: dict) -> list[str]:
    t = {k: str(v) for k, v in (tags or {}).items()}
    out = []
    if t.get('amenity') == 'school':
        out.append(K.SCHOOL)
    if t.get('amenity') == 'hospital':
        out.append(K.HOSPITAL)
    subway = t.get('station') == 'subway' or t.get('subway') == 'yes'
    if subway and (t.get('railway') == 'station' or t.get('public_transport') == 'station'):
        out.append(K.METRO)
    elif t.get('railway') == 'station':
        out.append(K.TRAIN_STATION)
    if t.get('highway') == 'bus_stop':
        out.append(K.BUS_STOP)
    if t.get('amenity') == 'place_of_worship' and t.get('religion') == 'muslim':
        out.append(K.MOSQUE)
    if t.get('leisure') == 'park' and t.get('name'):
        out.append(K.PARK)
    if t.get('shop') == 'mall':
        out.append(K.MALL)
    if t.get('shop') == 'supermarket':
        out.append(K.SUPERMARKET)
    if t.get('aeroway') == 'aerodrome' and t.get('iata'):
        out.append(K.AIRPORT)
    return out


def store(market: str, data: dict, now=None) -> int:
    """Upsert the elements of an Overpass JSON answer. Returns the rows written."""
    now, market, rows = now or timezone.now(), market.upper(), {}
    for el in (data or {}).get('elements', []):
        lat = el.get('lat', (el.get('center') or {}).get('lat'))
        lng = el.get('lon', (el.get('center') or {}).get('lon'))
        if lat is None or lng is None or el.get('type') not in ('node', 'way', 'relation'):
            continue
        tags = el.get('tags') or {}
        name = (tags.get('name:en') or tags.get('name') or '')[:200]
        for kind in classify(tags):
            rows[(el['type'], int(el['id']), kind)] = PointOfInterest(
                osm_type=el['type'], osm_id=int(el['id']), kind=kind, market_id=market, name=name,
                lat=float(lat), lng=float(lng), seen_at=now)
    with transaction.atomic():
        PointOfInterest.objects.bulk_create(list(rows.values()), batch_size=2000, update_conflicts=True,
                                            unique_fields=['osm_type', 'osm_id', 'kind'],
                                            update_fields=['market', 'name', 'lat', 'lng', 'seen_at'])
    return len(rows)


def fetch(bbox: str) -> dict:
    try:
        r = requests.post(settings.OSM_OVERPASS_URL, data={'data': overpass_query(bbox)}, timeout=200, stream=True,
                          headers={'User-Agent': 'realtron-poi-import/1.0'})
        r.raise_for_status()
        body = r.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as exc:
        raise RuntimeError(f'Overpass request failed ({exc.__class__.__name__})') from None
    if len(body) > MAX_BYTES:
        raise RuntimeError('Overpass answer is too large: use smaller areas')
    return json.loads(body)


def import_areas(areas: dict | None = None) -> dict:
    """Import every configured area, then drop rows not seen for OSM_POI_STALE_DAYS."""
    areas = settings.OSM_POI_AREAS if areas is None else areas
    out = {}
    for market, boxes in (areas or {}).items():
        for bbox in boxes:
            out[f'{market}:{bbox}'] = store(market, fetch(bbox))
    if out:
        cutoff = timezone.now() - timedelta(days=settings.OSM_POI_STALE_DAYS)
        out['removed'] = PointOfInterest.objects.filter(market_id__in=[m.upper() for m in areas],
                                                        seen_at__lt=cutoff).delete()[0]
    logger.info('geo.poi_import %s', out)
    return out


# ── Search and facts ─────────────────────────────────────────────────────────

def _distance_km(lat, lng, lat2, lng2):
    """Haversine between two expression pairs."""
    dlat, dlng = Radians(lat2) - Radians(lat), Radians(lng2) - Radians(lng)
    a = Power(Sin(dlat / 2), 2) + Cos(Radians(lat)) * Cos(Radians(lat2)) * Power(Sin(dlng / 2), 2)
    return Value(2 * EARTH_KM, output_field=FloatField()) * ASin(Sqrt(a))


def near_q(market: str, kind: str, within_m: int):
    """Exists(...) true for listings whose public point is within ``within_m`` of a POI of ``kind``."""
    km = max(MIN_RADIUS_M, min(MAX_RADIUS_M, within_m)) / 1000.0
    dlat = km / 111.32
    dlng = km / (111.32 * 0.4)            # generous box (cos 66°); the distance below is exact
    olat, olng = Cast(OuterRef('geo_lat'), FloatField()), Cast(OuterRef('geo_lng'), FloatField())
    pois = (PointOfInterest.objects.filter(market_id=market, kind=kind)
            .filter(lat__gte=OuterRef('geo_lat') - dlat, lat__lte=OuterRef('geo_lat') + dlat,
                    lng__gte=OuterRef('geo_lng') - dlng, lng__lte=OuterRef('geo_lng') + dlng)
            .annotate(d=_distance_km(olat, olng, F('lat'), F('lng')))
            .filter(d__lte=km))
    return Exists(pois)


def nearby(listing, kinds=None, km: float = NEARBY_KM) -> dict | None:
    """Nearest POI of each kind within ``km`` of the public point, distances rounded to 0.5 km."""
    lat, lng, market = getattr(listing, 'geo_lat', None), getattr(listing, 'geo_lng', None), listing.market_id
    if lat is None or lng is None or not market:
        return None
    lat, lng = float(lat), float(lng)
    dlat, dlng = km / 111.32, km / (111.32 * max(0.2, math.cos(math.radians(lat))))
    best: dict = {}
    for p in PointOfInterest.objects.filter(market_id=market, kind__in=kinds or K.values,
                                            lat__range=(lat - dlat, lat + dlat), lng__range=(lng - dlng, lng + dlng)):
        d = _haversine(lat, lng, p.lat, p.lng)
        if d <= km and (p.kind not in best or d < best[p.kind][0]):
            best[p.kind] = (d, p.name)
    if not best:
        return None
    return {'items': [{'kind': k, 'name': n or None, 'about_km': max(0.5, round(d * 2) / 2)}
                      for k, (d, n) in sorted(best.items(), key=lambda kv: kv[1][0])],
            'approximate': True, 'attribution': ATTRIBUTION}


def _haversine(lat1, lng1, lat2, lng2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))
