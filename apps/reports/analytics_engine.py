"""
BI analytics computation layer.

All functions are org-scoped and cache-friendly. Redis sorted sets power
the 24-hour agent speed leaderboard. Funnel and token usage are cached
for 5 minutes via the Django cache backend.
"""
import logging

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

logger = logging.getLogger(__name__)

_FUNNEL_TTL      = 60 * 5
_WA_TOKEN_TTL    = 60 * 5
_LEADERBOARD_TTL = 60 * 60 * 24
_LB_KEY          = 'analytics:{org_id}:leaderboard:spd'


# ── internal helpers ───────────────────────────────────────────────────────────

def _redis():
    import redis as redis_lib
    return redis_lib.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def _pct(a, b):
    return round(a / b * 100, 1) if b else 0.0


# ── 6-stage funnel ─────────────────────────────────────────────────────────────

def compute_funnel(org):
    """
    Return the 6-stage sales funnel for org.

    Stages map to the lead state machine:
      Discover  – all org leads
      Qualify   – status warm or qualified
      Verify    – left AI queue (org-scoped)
      Connect   – agent assigned or closed
      Negotiate – status qualified
      Transact  – closed routing + locked/released deal
    """
    cache_key = f'analytics:{org.id}:funnel'
    hit = cache.get(cache_key)
    if hit is not None:
        return hit

    from apps.leads.models import Lead
    from apps.escrow.models import EscrowDeal

    qs = Lead.objects.filter(organization=org)

    discover  = qs.count()
    qualify   = qs.filter(status__in=['warm', 'qualified']).count()
    verify    = qs.exclude(routing_state='ai_queue').count()
    connect   = qs.filter(routing_state__in=['agent_assigned', 'closed']).count()
    negotiate = qs.filter(status='qualified').count()
    transact  = EscrowDeal.objects.filter(
        property__organization=org,
        status__in=['locked', 'released'],
    ).count()

    stages = [
        {'stage': 'Discover',  'count': discover,  'conversion': 100.0},
        {'stage': 'Qualify',   'count': qualify,   'conversion': _pct(qualify,   discover)},
        {'stage': 'Verify',    'count': verify,    'conversion': _pct(verify,    discover)},
        {'stage': 'Connect',   'count': connect,   'conversion': _pct(connect,   discover)},
        {'stage': 'Negotiate', 'count': negotiate, 'conversion': _pct(negotiate, discover)},
        {'stage': 'Transact',  'count': transact,  'conversion': _pct(transact,  discover)},
    ]

    result = {
        'stages': stages,
        'total_leads': discover,
        'overall_conversion': _pct(transact, discover),
    }
    cache.set(cache_key, result, _FUNNEL_TTL)
    return result


FUNNEL_STEPS = ('leads', 'qualified', 'viewing', 'offer', 'won')


def compute_funnel_steps(org, p) -> dict:
    """
    FBG-137: the organization's leads created in period ``p`` (``performance.Period``), by the furthest
    step each reached: all → qualified → viewing booked → offer made → won. A lead counts at a step
    when it reached that step or a later one, so each step is a part of the one before.

    qualified: status warm/qualified · viewing: a visit not cancelled · offer: any offer on the lead ·
    won: its pipeline stage is of kind ``won``. Computed, not cached.
    """
    from django.db.models import Exists, OuterRef

    from apps.leads.models import Appointment, Lead, LeadOffer as Offer, PipelineStage

    leads = Lead.objects.filter(organization=org, created_at__gte=p.start, created_at__lt=p.end)
    won = Q(stage__kind=PipelineStage.Kind.WON)
    offer = won | Q(has_offer=True)
    viewing = offer | Q(has_viewing=True)
    qualified = viewing | Q(status__in=(Lead.Status.WARM, Lead.Status.QUALIFIED))
    counts = leads.annotate(
        has_offer=Exists(Offer.objects.filter(lead=OuterRef('pk'))),
        has_viewing=Exists(Appointment.objects.filter(lead=OuterRef('pk'))
                           .exclude(status=Appointment.Status.CANCELLED)),
    ).aggregate(leads=Count('pk'), qualified=Count('pk', filter=qualified), viewing=Count('pk', filter=viewing),
                offer=Count('pk', filter=offer), won=Count('pk', filter=won))
    steps, previous = [], None
    for key in FUNNEL_STEPS:
        n = counts[key] or 0
        steps.append({'key': key, 'count': n,
                      'pct_of_previous': 100.0 if previous is None else _pct(n, previous),
                      'pct_of_first': _pct(n, counts['leads'])})
        previous = n
    return {'from': p.first.isoformat(), 'to': p.last.isoformat(), 'steps': steps}


# ── WhatsApp token usage ───────────────────────────────────────────────────────

def compute_wa_token_usage(org):
    """
    Return last 6 months of WA token usage from Redis billing keys.
    Key pattern: billing:{org_id}:wa_tokens:{YYYY-MM}
    """
    cache_key = f'analytics:{org.id}:wa_tokens_agg'
    hit = cache.get(cache_key)
    if hit is not None:
        return hit

    now = timezone.now()
    months = []
    total = 0

    for i in range(5, -1, -1):                       # FBG-141: calendar months, each once
        y, m = divmod(now.year * 12 + now.month - 1 - i, 12)
        period = f'{y:04d}-{m + 1:02d}'
        redis_key = f'billing:{org.id}:wa_tokens:{period}'
        count = int(cache.get(redis_key) or 0)
        months.append({'period': period, 'tokens': count})
        total += count

    result = {
        'monthly': months,
        'current_period': now.strftime('%Y-%m'),
        'current_month': months[-1]['tokens'],
        'total_6m': total,
    }
    cache.set(cache_key, result, _WA_TOKEN_TTL)
    return result


# ── Agent speed leaderboard ────────────────────────────────────────────────────

def _board_agents(org):
    """Active agents who are active members of ``org`` (as ``performance.agents_of``; was ``Agent.organization``)."""
    from apps.reports.performance import agents_of
    return agents_of(org).filter(is_active=True)


def leaderboard_for_period(org, start, end, top_n: int = 10):
    """FBG-135: the ranking over the org's leads created in [start, end); computed, never cached."""
    from apps.agents.stats import compute_leaderboard
    rows = compute_leaderboard(_board_agents(org), organization=org, start=start, end=end)
    rows.sort(key=lambda r: (r['avg_response_time_hours'] is None, r['avg_response_time_hours'] or 0))
    return [{'rank': i + 1, 'agent_id': r['agent_id'], 'name': r['name'],
             'avg_response_time_hours': r['avg_response_time_hours'], 'closed_deals': r['closed_deals'],
             'rating': r['rating']} for i, r in enumerate(rows[:top_n])]


def _rebuild_leaderboard(org):
    """Compute leaderboard from DB and write to Redis sorted set."""
    from apps.agents.stats import compute_leaderboard

    rows = compute_leaderboard(_board_agents(org), organization=org)     # FBG-135: membership, org's leads

    key = _LB_KEY.format(org_id=org.id)
    try:
        r = _redis()
        mapping = {}
        for row in rows:
            score = row['avg_response_time_hours']
            mapping[str(row['agent_id'])] = score if score is not None else 9999.0
        if mapping:
            r.zadd(key, mapping)
            r.expire(key, _LEADERBOARD_TTL)
    except Exception:
        logger.warning('leaderboard ZADD failed org=%s', org.id)

    return rows


def get_agent_speed_leaderboard(org, top_n: int = 10):
    """
    Return top_n agents ranked by ascending response time (fastest first).
    Reads from Redis sorted set; falls back to DB if the key is absent.
    """
    key = _LB_KEY.format(org_id=org.id)
    try:
        r = _redis()
        entries = r.zrange(key, 0, top_n - 1, withscores=True)
        if entries:
            id_to_score = {int(aid): scr for aid, scr in entries}
            agents = list(_board_agents(org).filter(id__in=id_to_score.keys()))   # FBG-135: still members
            agents.sort(key=lambda a: id_to_score.get(a.id, 9999.0))
            rows = []
            for i, agent in enumerate(agents):
                scr = id_to_score.get(agent.id)
                rows.append({
                    'rank': i + 1,
                    'agent_id': agent.id,
                    'name': agent.name,
                    'avg_response_time_hours': None if scr == 9999.0 else scr,
                    'closed_deals': agent.closed_deals,
                    'rating': float(agent.rating),
                })
            return rows
    except Exception:
        logger.warning('leaderboard ZRANGE failed org=%s — rebuilding', org.id)

    rows = _rebuild_leaderboard(org)
    return [{
        'rank': r['rank'],
        'agent_id': r['agent_id'],
        'name': r['name'],
        'avg_response_time_hours': r['avg_response_time_hours'],
        'closed_deals': r['closed_deals'],
        'rating': r['rating'],
    } for r in rows[:top_n]]


def refresh_leaderboard(org):
    """Force-rebuild the sorted set. Call after agent stats change."""
    _rebuild_leaderboard(org)
