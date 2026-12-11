import logging
from celery import shared_task

logger = logging.getLogger(__name__)

# Re-use leads with status in these states for listing match alerts
_ALERT_STATUSES = ('new', 'warm', 'qualified')
# Intents that have no interest in buying/renting new listings
_SKIP_INTENTS = ('sell', 'tax')
# Max number of leads to notify per new property (prevents spam on popular cities)
_MAX_ALERT_RECIPIENTS = 50


@shared_task
def warm_search_cache(
    cache_key: str,
    city: str,
    location: str,
    area_marla,
    max_price,
    property_type: str,
    phone: str = '',
):
    """
    Runs all scrapers in the background, caches the combined results, and sends a
    WhatsApp follow-up to the user's phone if live listings were found.
    Called automatically on a cache miss so the WhatsApp reply path is never blocked.
    """
    from apps.config.services import SystemConfigService
    if not SystemConfigService.scraper_enabled():
        return 0

    from django.core.cache import cache
    from .scrapers.registry import search_all_scrapers

    try:
        results = search_all_scrapers(
            city=city, location=location, area_marla=area_marla,
            max_price=max_price, property_type=property_type,
        )
    except Exception as exc:
        logger.error(f"warm_search_cache: scraper failed key={cache_key}: {exc}")
        return 0

    if results:
        cache.set(cache_key, [r.to_dict() for r in results], timeout=1800)
    else:
        cache.set(cache_key, [], timeout=900)  # cache empty so we don't thrash

    logger.info(f"warm_search_cache: {len(results)} result(s) cached key={cache_key}")

    if phone and results:
        _send_scraped_followup(phone, results[:5], cache_key)

    return len(results)


def _send_scraped_followup(phone: str, results: list, cache_key: str = ''):
    """Send a brief WhatsApp message with live scraped listings."""
    try:
        from datetime import timedelta
        from django.utils import timezone
        from apps.notifications.delivery import enqueue_whatsapp_text
        count = len(results)
        lines = [f"🔍 Found {count} live listing{'s' if count != 1 else ''} from Zameen/Graana:\n"]
        for i, r in enumerate(results, 1):
            lines.append(r.format_wa(index=i))
        # T-1022b: outbox; one follow-up per search, stale after the 30-min cache
        enqueue_whatsapp_text(phone, "\n\n".join(lines), key=f'scrape_followup:{cache_key}:{phone}',
                              skip_window_check=True,
                              expires_at=timezone.now() + timedelta(minutes=30))
        logger.info(f"Queued scraped follow-up ({count} results)")
    except Exception as exc:
        logger.warning("_send_scraped_followup failed: %s", type(exc).__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def score_property_task(self, property_id: str):
    from .models import Property
    from .scoring import PropertyScoringEngine
    from apps.ai.scoring import score_property as _ai_score_property

    try:
        prop = Property.objects.prefetch_related(
            'verifications__document_scans'
        ).get(id=property_id)
    except Property.DoesNotExist:
        logger.warning(f"score_property: {property_id} not found")
        return

    # Always compute deterministic signals first — these are free and instant.
    signals  = PropertyScoringEngine.compute_signals(prop)
    baseline = PropertyScoringEngine.deterministic_score(signals)

    try:
        result = _ai_score_property(prop)
        score  = int(result.get('score') or baseline)
        risk   = result.get('risk') or PropertyScoringEngine.risk_from_score(score)
    except Exception as exc:
        logger.warning(f"AI scoring unavailable for {property_id}, using deterministic score: {exc}")
        score  = baseline
        risk   = PropertyScoringEngine.risk_from_score(baseline)
        result = {
            'score':   score,
            'risk':    risk,
            'factors': _signals_to_factors(signals),
            'suggestion': 'Based on market signals. AI analysis unavailable.',
            'source':  'deterministic',
        }

    prop.ai_score   = score
    prop.risk_level = risk
    prop.ai_analysis = {**result, 'signals': signals}
    prop.save(update_fields=['ai_score', 'risk_level', 'ai_analysis'])
    logger.info(f"Scored {property_id}: {score}/100 [{risk}] source={result.get('source','ai')}")


@shared_task
def notify_new_listing(property_id: str) -> int:
    """
    Alert the organization's matching leads when a listing is first published (KI-147; queued by
    ``lifecycle.announce``). Reads the listing again: it may have been taken down meanwhile.
    """
    from .models import Property
    prop = (Property.objects.select_related('organization')
            .filter(pk=property_id, status=Property.Status.PUBLISHED, organization__isnull=False).first())
    return _notify_matching_leads(prop) if prop is not None else 0


def _notify_matching_leads(prop) -> int:
    """
    Send a WhatsApp listing alert to the listing organization's own active leads whose city and
    budget match (KI-147). Capped at _MAX_ALERT_RECIPIENTS to prevent spam.
    """
    try:
        from django.db.models import Q
        from apps.leads.models import Lead
        from apps.notifications.delivery import enqueue_whatsapp_text

        city_lower = (prop.city or '').strip().lower()
        if not city_lower or not prop.organization_id:
            return 0

        candidates = (
            Lead.objects
            .filter(
                organization_id=prop.organization_id,
                city_interest__icontains=city_lower,
                city_interest__gt='',
                status__in=_ALERT_STATUSES,
            )
            .exclude(intent__in=_SKIP_INTENTS)
            .select_related('user', 'organization')
        )

        # Budget gate: only notify if lead's max budget covers this price (same currency).
        # A price "on request" stays hidden, so it decides nothing (FBG-169).
        if prop.price and not prop.price_on_request:
            candidates = candidates.filter(
                Q(budget_max__isnull=True) |
                Q(budget_max__gte=prop.price, budget_currency=prop.currency)
            )

        from apps.leads.privacy import withheld
        from .listing_search import price_text
        sent = 0
        for lead in candidates[:_MAX_ALERT_RECIPIENTS]:
            if not lead.user or not lead.user.phone or withheld(lead):
                continue
            try:
                area_str  = prop.size_display()
                price_str = price_text(prop) if prop.price else 'Price on request'
                area_line = f"📐 {area_str}\n" if area_str else ''
                msg = (
                    f"🏠 *New Listing in {prop.city}!*\n\n"
                    f"A property matching your search just went live:\n\n"
                    f"📋 *{prop.title}*\n"
                    f"📍 {prop.location}\n"
                    f"{area_line}"
                    f"💰 {price_str}\n\n"
                    "Reply here to get full details or book a visit! 🔑"
                )
                # T-1022a: outbox; one alert per (listing, lead) even if the task reruns.
                enqueue_whatsapp_text(lead.user.phone.lstrip('+'), msg,
                                      key=f'listing_alert:{prop.pk}:{lead.pk}',
                                      organization=lead.organization)
                sent += 1
            except Exception as exc:
                logger.warning(f"Listing alert WA failed lead={lead.id}: {exc}")

        logger.info(f"Sent {sent} listing alert(s) for property {prop.id} ({prop.city})")
        return sent
    except Exception as exc:
        logger.error(f"_notify_matching_leads failed for property {prop.id}: {exc}")
        return 0


def _signals_to_factors(signals: dict) -> list:
    factors = []
    tier_labels = {'tier_1': 'Premium location', 'tier_2': 'Mid-tier location', 'tier_3': 'Developing area'}
    factors.append(tier_labels.get(signals['location_tier'], 'Location assessed'))

    price_labels = {
        'fair':        'Price is in line with area benchmark',
        'underpriced': 'Priced below area benchmark — potential value buy',
        'overpriced':  'Priced above area benchmark',
        'unknown':     'Insufficient data for price comparison',
    }
    factors.append(price_labels.get(signals['price_signal'], 'Price assessed'))

    if signals['legal_status'] == 'verified':
        factors.append('Property is legally verified')
    elif signals['legal_status'] == 'disputed':
        factors.append('Legal status is disputed — high risk')

    return factors


@shared_task
def rescore_all_properties_task():
    """Re-score all active properties. Run from admin or management command."""
    from .models import Property
    ids = list(Property.objects.filter(is_active=True).values_list('id', flat=True))
    for pid in ids:
        score_property_task.delay(str(pid))
    logger.info(f"Queued rescore for {len(ids)} properties")
    return len(ids)


@shared_task(name='apps.properties.tasks.expire_listings')
def expire_listings():
    """T-1080: expire overdue listings and remind owners of upcoming expiry."""
    from apps.properties.lifecycle import expire_due, remind_expiring
    return {'expired': expire_due(), 'reminded': remind_expiring()}


@shared_task(name='apps.properties.tasks.refresh_duplicate_cluster')
def refresh_duplicate_cluster(property_id):
    """After a listing or its photos change: its duplicate cluster (T-4050)."""
    from .duplicates import refresh
    from .models import Property
    p = Property.objects.filter(pk=property_id).first()
    cluster = refresh(p) if p is not None else None
    return str(cluster.pk) if cluster is not None else None


@shared_task(name='apps.properties.tasks.rebuild_duplicate_clusters')
def rebuild_duplicate_clusters():
    """Nightly: every listing re-checked; stale clusters removed (T-4050)."""
    from .duplicates import rebuild
    return rebuild()
