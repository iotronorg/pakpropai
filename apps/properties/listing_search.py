"""
Listing search v2 (T-2030, ADR-034): one ``execute`` for REST, the AI tools and
(later) alerts. Hard filters, then a match score computed in SQL from weighted
factors, with reasons taken only from the listing's own fields.

Duplicates (T-4051, ADR-070): listings of one ``DuplicateCluster`` that match the
search are shown once, as the confirmed canonical copy or else the copy ranked
first; the other matching copies are attached to that hit as ``also_listed``.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.postgres.search import SearchQuery
from django.core import signing
from django.db.models import (
    BigIntegerField, Case, Count, DurationField, ExpressionWrapper, F, FloatField, IntegerField, OuterRef, Q,
    Subquery, Value, When, Window,
)
from django.db.models.functions import Cast, Coalesce, Extract, Greatest, Least, Round, RowNumber
from django.utils import timezone

from apps.markets.services import format_price

from .criteria import SearchCriteria
from .models import Amenity, ListingAmenity, Property
from .taxonomy import filter_all_amenities
from .text_search import SEARCH_CONFIG

MAX_LIMIT = 50
SORTS = ('relevance', 'newest', 'price_asc', 'price_desc')
FRESH_DAYS = 90
SCALE = 100_000                     # integer sort key: exact comparison in the cursor
BASE_VERSION = 'v1'
WEIGHTS = {'price': 25, 'location': 20, 'amenities': 15, 'size': 10, 'style': 10,
           'freshness': 10, 'quality': 5, 'verification': 5}
_SALT = 'listing-search-cursor'
_BIG = 2 ** 62
ALSO_LISTED_SHOWN = 5               # copies listed per hit; ``also_listed_count`` has them all


class CursorInvalid(ValueError):
    pass


@dataclass
class Hit:
    listing: Property
    score: int
    reasons: list
    tradeoffs: list
    also_listed: list = field(default_factory=list)       # other matching copies of the same property
    also_listed_count: int = 0
    reason_codes: list = field(default_factory=list)      # FBG-148: [{code, values}], same order as reasons
    tradeoff_codes: list = field(default_factory=list)


@dataclass
class SearchResult:
    hits: list
    total: int
    criteria: SearchCriteria
    ranking_version: str
    next_cursor: str | None = None
    facets: dict | None = None
    relaxations: list = field(default_factory=list)
    sort: str = 'relevance'                  # the sort applied (KI-134: an empty search is newest first)


# ── Weights ───────────────────────────────────────────────────────────────────

def weights_for(market: str) -> tuple[dict, str]:
    """``Market.settings['ranking_weights']`` over the defaults; invalid values are ignored."""
    from apps.markets.models import Market
    conf = Market.objects.filter(code=market).values_list('settings', flat=True).first() or {}
    own = conf.get('ranking_weights')
    own = {k: v for k, v in (own if isinstance(own, dict) else {}).items()
           if k in WEIGHTS and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100}
    weights = {**WEIGHTS, **own}
    if not own or not any(weights.values()):
        return dict(WEIGHTS), BASE_VERSION
    digest = hashlib.sha256(json.dumps(weights, sort_keys=True).encode()).hexdigest()[:6]
    return weights, f'{BASE_VERSION}-{market}-{digest}'


# ── Hard filters ──────────────────────────────────────────────────────────────

def _m2(value, unit):
    return float(value) * Property._SQM_FACTORS[unit]


def _price_q(price) -> Q:
    """
    Same currency and comparable period. Price-on-request listings never match a
    price filter: matching would reveal the hidden price.
    """
    def band(field_name, factor):
        q = Q()
        if price.min is not None:
            q &= Q(**{f'{field_name}__gte': price.min * factor})
        if price.max is not None:
            q &= Q(**{f'{field_name}__lte': price.max * factor})
        return q

    q = Q(currency=price.currency, price_on_request=False, price__isnull=False)
    if price.period in ('month', 'year'):
        month = (1, 12) if price.period == 'month' else (None, None)
        if month[0]:
            return q & ((Q(price_type='per_month') & band('price', 1)) | (Q(price_type='per_year') & band('price', 12)))
        monthly = Q(price_type='per_month')
        if price.min is not None:
            monthly &= Q(price__gte=-(-price.min // 12))
        if price.max is not None:
            monthly &= Q(price__lte=price.max // 12)
        return q & ((Q(price_type='per_year') & band('price', 1)) | monthly)
    if price.period in ('total', 'sqm'):
        q &= Q(price_type='total' if price.period == 'total' else 'per_sqm')
    return q & band('price', 1)


def _place_q(loc) -> Q:
    """Listings matched to the node or below; unmatched listings by their own text."""
    q = loc.descendants_q('location_ref__path')
    if loc.level == 'country':
        return q | Q(location_ref__isnull=True)
    if loc.level == 'region':
        return q
    names = [loc.name, *(a for a in loc.aliases or [] if isinstance(a, str) and a.strip())]
    text = Q()
    target = 'city' if loc.level == 'city' else 'location'
    for n in names:
        text |= Q(**{f'{target}__iexact' if target == 'city' else f'{target}__icontains': n})
    if loc.level != 'city':
        city = loc.parent
        while city is not None and city.level != 'city':
            city = city.parent
        if city is not None:
            text &= Q(city__iexact=city.name)
    return q | (Q(location_ref__isnull=True) & text)


def _locations(ids):
    from apps.locations.models import Location
    return list(Location.objects.filter(pk__in=ids, is_active=True).select_related('parent__parent__parent'))


def filtered(c: SearchCriteria, viewer_org=None, *, skip: frozenset = frozenset()):
    now = timezone.now()
    qs = (Property.objects.visible_to(viewer_org)
          .filter(Q(market_id=c.market) | Q(market__isnull=True, country=c.market)))
    if c.purpose and 'purpose' not in skip:
        qs = qs.filter(purpose=c.purpose)
    if c.category:
        qs = qs.filter(category=c.category)
    if c.subtypes and 'subtypes' not in skip:
        qs = qs.filter(subtype__in=c.subtypes)
    place = c.location
    if place.location_ids:
        q = Q()
        for loc in _locations(place.location_ids):
            q |= _place_q(loc)
        qs = qs.filter(q) if q else qs.none()
    if place.free_text and 'area' not in skip:
        for part in [p.strip() for p in place.free_text.split(',') if p.strip()]:
            qs = qs.filter(Q(location__icontains=part) | Q(city__icontains=part))
    if place.geo:
        from apps.geo.search import within_bbox, within_radius
        g = place.geo
        qs = (within_radius(qs, g.lat, g.lng, g.radius_m / 1000.0) if g.type == 'radius'
              else within_bbox(qs, g.min_lng, g.min_lat, g.max_lng, g.max_lat))
    if c.near and 'near' not in skip:                      # T-4080: OSM points of interest
        from apps.geo.poi import near_q
        for n in c.near:
            qs = qs.filter(near_q(c.market, n.kind, n.within_m))
    p = c.price
    if (p.min is not None or p.max is not None) and 'price' not in skip:
        qs = qs.filter(_price_q(p))
    for name in ('bedrooms', 'bathrooms'):
        rooms = getattr(c, name)
        if name in skip:
            continue
        if rooms.min is not None:
            qs = qs.filter(**{f'{name}__gte': rooms.min})
        if rooms.max is not None:
            qs = qs.filter(**{f'{name}__lte': rooms.max})
    if 'size' not in skip:
        if c.size.min is not None:
            qs = qs.filter(size_m2__gte=_m2(c.size.min, c.size.unit) * 0.995)
        if c.size.max is not None:
            qs = qs.filter(size_m2__lte=_m2(c.size.max, c.size.unit) * 1.005)
    keys = [*([] if 'amenities' in skip else c.amenities_required), *c.accessibility]
    if keys:
        qs = filter_all_amenities(qs, keys)
    if c.furnishing and 'furnishing' not in skip:
        qs = qs.filter(furnished_status=c.furnishing)
    if c.completion and 'completion' not in skip:
        qs = qs.filter(construction_status=c.completion)
    if c.pets_allowed is not None:
        qs = qs.filter(pets_allowed=c.pets_allowed)
    if c.installments:
        qs = qs.filter(installment_available=True)
    if c.rent_cheques_min:                                  # AE attribute (T-5015); unknown = no match
        qs = qs.filter(attributes__rent_cheques__gte=c.rent_cheques_min)
    if c.verified_only:
        qs = qs.filter(legal_status=Property.LegalStatus.VERIFIED)
    if c.listed_within_days:
        qs = qs.annotate(_listed=Coalesce('published_at', 'created_at')).filter(
            _listed__gte=now - timedelta(days=c.listed_within_days))
    if c.keywords and 'keywords' not in skip:
        qs = qs.filter(search_tsv=SearchQuery(c.keywords, search_type='plain', config=SEARCH_CONFIG))
    return qs


# ── Score ─────────────────────────────────────────────────────────────────────

def _f(value):
    return Value(float(value), output_field=FloatField())


def _clip(expr):
    return Greatest(_f(0), Least(_f(1), expr))


def _factors(c: SearchCriteria, as_of: datetime) -> dict:
    """Only factors the criteria make meaningful; each is 0–1."""
    out = {}
    if c.price.max:
        # Full marks up to 80 % of the budget, half at the limit.
        monthly = c.price.period == 'month'
        yearly = c.price.period == 'year'
        price = Cast('price', FloatField())
        if monthly:
            price = Case(When(price_type='per_year', then=price / 12.0), default=price, output_field=FloatField())
        elif yearly:
            price = Case(When(price_type='per_month', then=price * 12.0), default=price, output_field=FloatField())
        out['price'] = _clip(_f(1) - (price / float(c.price.max) - _f(0.8)) * 2.5)
    if c.location.geo and c.location.geo.type == 'radius':
        out['location'] = _clip(_f(1) - F('distance_km') * 1000.0 / float(c.location.geo.radius_m))
    elif c.location.location_ids:
        out['location'] = Case(When(location_ref__isnull=False, then=_f(1)), default=_f(0.5),
                               output_field=FloatField())
    if c.amenities_preferred:
        n = (ListingAmenity.objects.filter(property=OuterRef('pk'), amenity__key__in=c.amenities_preferred)
             .order_by().values('property').annotate(n=Count('amenity', distinct=True)).values('n'))
        out['amenities'] = Cast(Coalesce(Subquery(n, output_field=IntegerField()), 0), FloatField()) / float(
            len(c.amenities_preferred))
    if c.size.min is not None and c.size.max is not None:
        lo, hi = _m2(c.size.min, c.size.unit), _m2(c.size.max, c.size.unit)
        half = max((hi - lo) / 2, hi * 0.005)
        size = Cast('size_m2', FloatField())
        out['size'] = _clip(_f(1) - Greatest(size - _f((hi + lo) / 2), _f((hi + lo) / 2) - size) / (2 * half))
    if c.soft_preferences.style:
        styles = c.soft_preferences.style
        out['style'] = sum((Case(When(search_tsv=SearchQuery(s, search_type='plain', config=SEARCH_CONFIG),
                                      then=_f(1)), default=_f(0), output_field=FloatField())
                            for s in styles), _f(0)) / float(len(styles))
    age = ExpressionWrapper(Value(as_of) - Coalesce('published_at', 'created_at'), output_field=DurationField())
    out['freshness'] = _clip(_f(1) - Cast(Extract(age, 'epoch'), FloatField()) / float(FRESH_DAYS * 86400))
    out['quality'] = _clip(Coalesce(Cast('ai_score', FloatField()), _f(50)) / 100.0)
    out['verification'] = Case(When(legal_status='verified', then=_f(1)), When(legal_status='disputed', then=_f(0)),
                               default=_f(0.3), output_field=FloatField())
    return out


def _scored(qs, c, as_of, weights):
    factors = _factors(c, as_of)
    names = [n for n in factors if weights[n] > 0]
    qs = qs.annotate(**{f'f_{n}': factors[n] for n in names})
    total = sum(weights[n] for n in names)
    if not total:
        return qs.annotate(score=_f(0)), []
    return qs.annotate(score=sum((F(f'f_{n}') * _f(weights[n]) for n in names), _f(0)) / float(total)), names


def _sort_key(sort: str, c: SearchCriteria):
    """Integer key; larger first."""
    if sort == 'newest':
        from .models import listed_at_key
        return listed_at_key()                     # matches the index prop_newest_idx (KI-134)
    if sort in ('price_asc', 'price_desc'):
        # Hidden prices and other currencies go last, in no price order.
        sign = -1 if sort == 'price_asc' else 1
        currency = c.price.currency or _market_currency(c.market)
        return Case(When(price_on_request=False, price__isnull=False, currency=currency,
                         then=F('price') * Value(sign, output_field=BigIntegerField())),
                    default=Value(-_BIG), output_field=BigIntegerField())
    return Cast(Round(F('score') * float(SCALE)), BigIntegerField())


def _market_currency(market):
    from apps.markets.services import get_market
    return get_market(market).default_currency


# ── Cursor ────────────────────────────────────────────────────────────────────

def _digest(c: SearchCriteria, sort: str, version: str, viewer_org, collapse: bool = True) -> str:
    parts = [c.model_dump(mode='json'), sort, version, str(getattr(viewer_org, 'pk', viewer_org) or '')]
    if not collapse:
        parts.append('all-copies')          # a cursor never moves between collapsed and full results
    raw = json.dumps(parts, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _read_cursor(token: str, digest: str):
    try:
        data = signing.loads(token, salt=_SALT, max_age=86400)
        if data['d'] != digest:
            raise CursorInvalid('The cursor belongs to another search.')
        return int(data['k']), str(data['i']), datetime.fromisoformat(data['t'])
    except (signing.BadSignature, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, CursorInvalid):
            raise
        raise CursorInvalid('Invalid or expired cursor.') from None


# ── Explanations (only facts stored on the listing) ───────────────────────────

def _labels(keys) -> dict:
    return {a.key: (a.labels or {}).get('en') or a.key.replace('_', ' ') for a in Amenity.objects.filter(key__in=keys)}


def size_text(p: Property) -> str:
    return f'{float(p.size_value):g} {p.size_unit}' if p.size_value and p.size_unit else ''


def _market(p: Property) -> str:
    return (getattr(p, 'market_id', None) or p.country or '').upper()


def shown_price(p: Property) -> tuple[int | None, str]:
    """
    ``(price, price_type)`` as consumers see it: in markets that quote rents per year (AE),
    a monthly rent is shown per year (x 12, exact). Elsewhere, as entered (T-5015).
    """
    from .criteria import rent_period
    if (p.price and p.price_type == Property.PriceType.PER_MONTH and p.purpose != Property.Purpose.SALE
            and rent_period(_market(p)) == 'year'):
        return p.price * 12, Property.PriceType.PER_YEAR
    return p.price, p.price_type


def rent_terms(p: Property) -> dict | None:
    """AE rental terms from the market attributes; ``None`` for sales or when nothing is known."""
    if p.purpose == Property.Purpose.SALE:
        return None
    attrs = p.attributes or {}
    terms = {'cheques': attrs.get('rent_cheques'), 'chiller_free': attrs.get('chiller_free'),
             'deposit': None if p.price_on_request else p.deposit}
    return terms if any(v is not None for v in terms.values()) else None


def price_text(p: Property) -> str:
    if p.price_on_request:
        return 'Price on request'
    price, price_type = shown_price(p)
    suffix = {'per_month': ' per month', 'per_year': ' per year', 'per_sqm': ' per m²'}.get(price_type, '')
    text = format_price(price, p.currency) + (suffix if price else '')
    cheques = (rent_terms(p) or {}).get('cheques')
    if price and isinstance(cheques, int) and not isinstance(cheques, bool):
        text += f" · {cheques} cheque{'s' if cheques != 1 else ''}"
    return text


def _explain(p, c, names, weights, labels, keys, as_of, *, coded: bool = False):
    """``(reasons, tradeoffs)``: English sentences. ``coded`` adds, for each, ``{code, values}`` (FBG-148) so a
    client can say it in the reader's language: ``((reasons, reason_codes), (tradeoffs, tradeoff_codes))``."""
    good, bad = [], []

    def add(weight, text, code, **values):
        good.append((weight, text, code, values))

    def against(weight, text, code, **values):
        bad.append((weight, text, code, values))

    f = {n: getattr(p, f'f_{n}') or 0.0 for n in names}
    if c.price.max:
        price, price_type = shown_price(p)
        add(weights['price'] * max(f.get('price', 0), 0.5), f'Within your budget ({price_text(p)})', 'within_budget',
            price=None if p.price_on_request else price, currency=p.currency, price_type=price_type)
        if f.get('price', 1) < 0.6:
            against(weights['price'], 'Near the top of your budget', 'near_budget_top')
    if c.location.geo and c.location.geo.type == 'radius':
        add(weights['location'] * f.get('location', 0), f'{p.distance_km:.1f} km from the point you chose',
            'distance', km=round(float(p.distance_km), 1))
    elif c.location.location_ids or c.location.free_text:
        add(weights['location'] * f.get('location', 0.5), f'In {p.location}, {p.city}', 'in_area',
            location=p.location, city=p.city)
        if c.location.location_ids and p.location_ref_id is None:
            against(weights['location'] / 2, 'Area taken from the lister\'s text, not matched on our map',
                    'area_from_text')
    if c.bedrooms.min is not None:
        add(20, f'{p.bedrooms} bedroom{"s" if p.bedrooms != 1 else ""} (you asked for {c.bedrooms.min}+)',
            'bedrooms', bedrooms=p.bedrooms, asked=c.bedrooms.min)
    if c.size.min is not None or c.size.max is not None:
        add(weights['size'] * f.get('size', 1), f'{size_text(p)} fits the size you asked for', 'size_fits',
            size_value=float(p.size_value) if p.size_value is not None else None, size_unit=p.size_unit or None)
    for k in [*c.amenities_required, *c.accessibility]:
        add(18, f'{labels.get(k, k)} listed in amenities', 'amenity_listed', amenity=k)
    for k in c.amenities_preferred:
        if k in keys:
            add(weights['amenities'], f'{labels.get(k, k)} listed in amenities', 'amenity_listed', amenity=k)
        else:
            against(weights['amenities'], f'{labels.get(k, k)} not listed', 'amenity_missing', amenity=k)
    days = max(0, (as_of - (p.published_at or p.created_at)).days)
    if days <= 7:
        add(weights['freshness'], 'Listed today' if days == 0 else f'Listed {days} day{"s" if days != 1 else ""} ago',
            'listed_recently', days=days)
    elif days > 60:
        against(weights['freshness'], f'Listed {days} days ago', 'listed_long_ago', days=days)
    if p.legal_status == Property.LegalStatus.VERIFIED:
        add(weights['verification'], 'Documents verified', 'documents_verified')
    elif p.legal_status == Property.LegalStatus.DISPUTED:
        against(100, 'Legal status is disputed', 'legal_disputed')
    else:
        against(weights['verification'], 'Documents not verified', 'documents_unverified')
    if p.status == Property.Status.UNDER_OFFER:
        against(90, 'Already under offer', 'under_offer')
    if p.price_on_request:
        against(30, 'Price on request', 'price_on_request')

    def top(items, n):
        chosen = sorted(items, key=lambda x: -x[0])[:n]               # stable sort
        return [t for _, t, _, _ in chosen], [{'code': code, 'values': v} for _, _, code, v in chosen]
    (reasons, reason_codes), (tradeoffs, tradeoff_codes) = top(good, 3), top(bad, 1)
    if coded:
        return (reasons, reason_codes), (tradeoffs, tradeoff_codes)
    return reasons, tradeoffs


def summary(p: Property) -> dict:
    """Public listing facts shared by search results, chat cards and the AI tools."""
    from .public_listings import public_text
    return {
        'id': str(p.pk), 'ref_no': p.ref_no, 'title': public_text(p, p.title), 'city': p.city, 'location': p.location,
        'price': None if p.price_on_request else p.price, 'currency': p.currency, 'price_type': p.price_type,
        'purpose': p.purpose, 'category': p.category, 'subtype': p.subtype, 'size': size_text(p),
        'size_value': float(p.size_value) if p.size_value is not None else None,       # FBG-146
        'size_unit': p.size_unit or None,
        'bedrooms': p.bedrooms, 'bathrooms': p.bathrooms,
        'verified': p.legal_status == Property.LegalStatus.VERIFIED,
        'price_display': price_text(p), 'rent_terms': rent_terms(p),
    }


# ── Duplicates (T-4051, ADR-070) ──────────────────────────────────────────────

def collapse_default() -> bool:
    return bool(getattr(settings, 'SEARCH_COLLAPSE_DUPLICATES', True))


def _collapsed(qs):
    """
    Keep one listing per group among the rows of ``qs`` (already filtered, scored and
    keyed): a confirmed cluster's canonical copy when it is among them, else the
    first in the result order. Ranked in a subquery, before any cursor condition,
    so a hidden copy never comes back on a later page.

    Only clustered rows are ranked: a listing outside any cluster is alone in its
    group, so it always stays. Ranking every match cost a disk sort of the whole
    result set (T-6020: 500 ms for a broad query at 100k listings).
    """
    canonical = Case(When(duplicate_cluster__status='confirmed', duplicate_cluster__canonical_id=F('pk'),
                          then=Value(1)), default=Value(0), output_field=IntegerField())
    ranked = (qs.filter(duplicate_cluster_id__isnull=False)
              .annotate(_dup_rank=Window(RowNumber(), partition_by=[F('duplicate_cluster_id')],
                                         order_by=[canonical.desc(), F('sort_key').desc(), F('pk').asc()])))
    return qs.filter(Q(duplicate_cluster_id__isnull=True) | Q(pk__in=ranked.filter(_dup_rank=1).values('pk')))


def _collapsed_total(base) -> int:
    """Groups among ``base``: listings outside a cluster, plus one per cluster."""
    n = base.order_by().aggregate(single=Count('pk', filter=Q(duplicate_cluster_id__isnull=True)),
                                  clusters=Count('duplicate_cluster_id', distinct=True))
    return n['single'] + n['clusters']


def _in_copy_order(qs):
    """
    Priced copies by price, then age; copies with the price on request last, in age
    order (their position must not reveal the price).
    """
    return (qs.select_related('organization')
            .order_by('price_on_request', Case(When(price_on_request=False, then=F('price')), default=None),
                      'created_at', 'pk'))


def _also_listed(base, rows) -> dict:
    """{shown listing id: [other matching copies]}, in ``_in_copy_order``."""
    by_cluster = {p.duplicate_cluster_id: p.pk for p in rows if p.duplicate_cluster_id}
    if not by_cluster:
        return {}
    out = {pk: [] for pk in by_cluster.values()}
    copies = _in_copy_order(base.filter(duplicate_cluster_id__in=list(by_cluster)).exclude(pk__in=[p.pk for p in rows]))
    for q in copies:
        out[by_cluster[q.duplicate_cluster_id]].append(q)
    return out


def other_copies(p: Property) -> tuple[list[dict], int]:
    """
    KI-126: the other public copies of one listing, for its own page: the first
    ``ALSO_LISTED_SHOWN`` and how many there are. No search filters apply here, so the
    listing page may show a copy that a filtered search left out.
    """
    if not p.duplicate_cluster_id or not collapse_default():
        return [], 0
    copies = Property.objects.visible_to(None).filter(duplicate_cluster_id=p.duplicate_cluster_id).exclude(pk=p.pk)
    shown = [copy_summary(q) for q in _in_copy_order(copies)[:ALSO_LISTED_SHOWN]]
    return shown, len(shown) if len(shown) < ALSO_LISTED_SHOWN else copies.count()


def copy_summary(p: Property) -> dict:
    """What a result says about another copy: enough to open it and see who lists it at what price."""
    from .public_listings import slug
    org = p.organization if p.listing_owner_type == Property.ListingOwnerType.ORGANIZATION else None
    return {'id': str(p.pk), 'ref_no': p.ref_no, 'slug': slug(p),
            'price': None if p.price_on_request else p.price, 'currency': p.currency, 'price_type': p.price_type,
            'lister_type': p.listing_owner_type, 'lister_name': org.name if org else None,
            'verified': p.legal_status == Property.LegalStatus.VERIFIED}


# ── Execute ───────────────────────────────────────────────────────────────────

FACET_FIELDS = ('purpose', 'category', 'subtype', 'bedrooms')
FACET_TOP = 15


def _top(counts: dict) -> dict:
    """The FACET_TOP biggest buckets, most listings first, ties by value (as the database orders them)."""
    return {str(k): n for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:FACET_TOP]}


def facets(qs) -> dict:
    """
    Listing counts per purpose, category, subtype, bedrooms and amenity (KI-068).

    The four column facets come from one scan grouped by all four columns (a few hundred combinations),
    summed here; four separate scans cost 4x. ``filtered()`` joins only many-to-one relations (market,
    location), so each listing appears once and no DISTINCT is needed. Amenity counts group by
    ``amenity_id``: ``(property, amenity)`` is unique, so a plain count is the number of listings.
    """
    qs = qs.order_by()
    counts = {name: {} for name in FACET_FIELDS}
    for *values, n in qs.values_list(*FACET_FIELDS).annotate(n=Count('pk')).order_by():
        for name, value in zip(FACET_FIELDS, values):
            if value is not None:
                counts[name][value] = counts[name].get(value, 0) + n
    by_amenity = dict(ListingAmenity.objects.filter(property__in=qs.values('pk')).order_by()
                      .values_list('amenity_id').annotate(n=Count('pk')))
    keys = dict(Amenity.objects.filter(pk__in=by_amenity).values_list('pk', 'key'))
    amenities = _top({keys[pk]: n for pk, n in by_amenity.items() if pk in keys})
    return {**{name: _top(counts[name]) for name in FACET_FIELDS}, 'amenities': amenities}


def relaxations(c: SearchCriteria, viewer_org=None) -> list[dict]:
    """For an empty result: how many listings match when one condition is dropped."""
    active = []
    if c.price.min is not None or c.price.max is not None:
        active.append('price')
    active += [n for n in ('bedrooms', 'bathrooms') if getattr(c, n).min is not None or getattr(c, n).max is not None]
    if c.size.min is not None or c.size.max is not None:
        active.append('size')
    for name, on in (('amenities', c.amenities_required), ('subtypes', c.subtypes), ('furnishing', c.furnishing),
                     ('completion', c.completion), ('keywords', c.keywords),
                     ('area', c.location.free_text and (c.location.location_ids or c.location.geo))):
        if on:
            active.append(name)
    out = [{'drop': n, 'count': filtered(c, viewer_org, skip=frozenset({n})).count()} for n in active]
    return sorted((r for r in out if r['count']), key=lambda r: -r['count'])[:3]


def narrows(c: SearchCriteria) -> bool:
    """
    True when the criteria filter or score by anything besides the market (KI-134).
    ``confidence``, ``unsupported_requests``, ``missing_required``, ``any_purpose``,
    the price/size units and ``soft_preferences.notes`` change neither the rows nor
    their relevance. ``tests/test_search_empty.py`` fails when a criteria field is
    added, so each new field must be classified here.
    """
    loc, p = c.location, c.price
    return any((
        c.purpose, c.category, c.subtypes, loc.location_ids, loc.free_text, loc.geo,
        p.min is not None, p.max is not None,
        *(getattr(r, b) is not None for r in (c.bedrooms, c.bathrooms, c.size) for b in ('min', 'max')),
        c.amenities_required, c.amenities_preferred, c.accessibility, c.furnishing, c.completion,
        c.pets_allowed is not None, c.installments, c.rent_cheques_min, bool(c.near), c.verified_only, c.listed_within_days,
        c.keywords,
        c.soft_preferences.style,
    ))


def execute(c: SearchCriteria, *, viewer_org=None, sort: str = 'relevance', limit: int = 20, cursor: str = '',
            with_facets: bool = False, with_relaxations: bool = True,
            collapse_duplicates: bool | None = None) -> SearchResult:
    """
    ``c`` must come from ``criteria.prepare``. ``collapse_duplicates`` (default
    ``SEARCH_COLLAPSE_DUPLICATES``) shows each duplicate cluster once; ``total``
    then counts properties, not listings. Facets always count listings.
    """
    if sort not in SORTS:
        raise ValueError('sort')
    if sort == 'relevance' and not narrows(c):
        # Owner decision 2026-11-30 (KI-134): with nothing to rank by, show the newest listings.
        # Scoring every listing in the market cost 354 ms at 100k; the index walk stops after a page.
        sort = 'newest'
    collapse = collapse_default() if collapse_duplicates is None else bool(collapse_duplicates)
    limit = max(1, min(int(limit), MAX_LIMIT))
    weights, version = weights_for(c.market)
    digest = _digest(c, sort, version, viewer_org, collapse)
    last, as_of = None, timezone.now()
    if cursor:
        key, pk, as_of = _read_cursor(cursor, digest)
        last = (key, pk)

    base = filtered(c, viewer_org)
    total = _collapsed_total(base) if collapse else base.count()
    qs, names = _scored(base, c, as_of, weights)
    qs = qs.annotate(sort_key=_sort_key(sort, c))
    if collapse:
        qs = _collapsed(qs)
    if last:
        qs = qs.filter(Q(sort_key__lt=last[0]) | Q(sort_key=last[0], pk__gt=last[1]))
    rows = list(qs.prefetch_related('amenities').order_by('-sort_key', 'pk')[:limit + 1])
    more, rows = len(rows) > limit, rows[:limit]

    labels = _labels([*c.amenities_required, *c.amenities_preferred, *c.accessibility])
    copies = _also_listed(base, rows) if collapse else {}
    hits = []
    for p in rows:
        (reasons, reason_codes), (tradeoffs, tradeoff_codes) = _explain(
            p, c, names, weights, labels, {a.key for a in p.amenities.all()}, as_of, coded=True)
        others = copies.get(p.pk, [])
        hits.append(Hit(p, round((p.score or 0) * 100), reasons, tradeoffs,
                        [copy_summary(q) for q in others[:ALSO_LISTED_SHOWN]], len(others),
                        reason_codes, tradeoff_codes))
    next_cursor = None
    if more:
        next_cursor = signing.dumps({'k': rows[-1].sort_key, 'i': str(rows[-1].pk), 't': as_of.isoformat(),
                                     'd': digest}, salt=_SALT)
    return SearchResult(hits, total, c, version, next_cursor, facets(base) if with_facets else None,
                        relaxations(c, viewer_org) if with_relaxations and not total else [], sort=sort)


_POSITION = re.compile(r'#?(\d{1,2})')


def find(ref: str, viewer_org=None, last_results=()) -> Property | None:
    """A visible listing by id, reference number, or position in the last results ("2")."""
    import uuid
    ref = str(ref or '').strip()
    qs = Property.objects.visible_to(viewer_org).prefetch_related('amenities')
    if m := _POSITION.fullmatch(ref):
        n = int(m.group(1))
        if not 1 <= n <= len(last_results):
            return None
        ref = str(last_results[n - 1])
    try:
        return qs.filter(pk=uuid.UUID(ref)).first()
    except ValueError:
        return qs.filter(ref_no__iexact=ref).first() if ref else None
