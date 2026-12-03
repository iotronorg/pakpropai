"""
What the lead's person was looking for with the AI assistant (FBG-044): the last search
criteria, the shortlist and the latest results, from ``ConversationState``. Privacy review:
only search fields (no free text, no contact details, no AI memory), listings reduced to
id/title/price/place/status; the organization's own conversation first, else the platform one.
"""
from __future__ import annotations

CRITERIA_FIELDS = ('intent', 'purpose', 'city', 'area', 'areas', 'location', 'property_type', 'listing_type',
                   'bedrooms', 'bedrooms_min', 'bathrooms', 'budget_min', 'budget_max', 'price_min', 'price_max',
                   'currency', 'size_min', 'size_max', 'area_unit', 'furnished', 'sort')


def _listings(ids, limit=10) -> list[dict]:
    from apps.properties.models import Property
    clean = [str(i) for i in (ids or []) if i][:limit]
    if not clean:
        return []
    rows = {str(p.pk): p for p in Property.objects.filter(pk__in=clean)}
    return [{'id': pid, 'title': p.title, 'price': p.price, 'currency': p.currency, 'city': p.city,
             'location': p.location, 'status': p.status} for pid in clean if (p := rows.get(pid)) is not None]


def for_lead(lead) -> dict:
    from apps.conversations.models import Conversation, ConversationState
    empty = {'criteria': {}, 'shortlist': [], 'recent_results': [], 'language': None, 'market': None,
             'channel': None, 'updated_at': None}
    if not lead.user_id:
        return empty
    convs = Conversation.objects.filter(user_id=lead.user_id)
    own = convs.filter(organization_id=lead.organization_id).order_by('-last_message_at').first()
    # FBG-065: the team typed the number in; what the person did elsewhere is not theirs to read
    conv = own if lead.source == lead.Source.MANUAL else (
            own or convs.filter(organization__isnull=True).order_by('-last_message_at').first())
    if conv is None:
        return empty
    state = ConversationState.objects.filter(conversation=conv).first()
    if state is None:
        return {**empty, 'language': conv.language or None, 'market': conv.market_code or None,
                'channel': conv.channel}
    raw = state.active_criteria if isinstance(state.active_criteria, dict) else {}
    criteria = {k: raw[k] for k in CRITERIA_FIELDS if raw.get(k) not in (None, '', [])}
    return {'criteria': criteria, 'shortlist': _listings(state.shortlist), 'recent_results': _listings(state.last_results, 5),
            'language': conv.language or None, 'market': conv.market_code or None, 'channel': conv.channel,
            'updated_at': state.updated_at}
