"""What an organization has used of its plan: ``billing/usage/`` (its own) and the billing admin (FBG-168)."""
from django.utils import timezone

from .ledger import UsageLedger
from .limits import DIMENSION_KEY_MAP, limits_for


def plan_usage(org) -> dict:
    """``{plan, limits, usage: {agents, inventory, wa_tokens: {used, limit, remaining}}}``; a null limit is unlimited."""
    plan, org_id = getattr(org, 'plan', None) or 'trial', str(org.pk)
    limits = limits_for(plan)
    used = {'agents': UsageLedger.get_agent_count(org_id), 'inventory': UsageLedger.get_inventory_count(org_id),
            'wa_tokens': UsageLedger.get_wa_token_count(org_id)}
    usage = {}
    for name, count in used.items():
        limit = limits.get(DIMENSION_KEY_MAP[name])
        usage[name] = {'used': count, 'limit': limit, 'remaining': None if limit is None else max(limit - count, 0)}
    usage['wa_tokens']['period'] = timezone.now().strftime('%Y-%m')
    return {'plan': plan, 'limits': limits, 'usage': usage}
