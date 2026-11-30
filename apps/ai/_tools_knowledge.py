"""get_market_info: cited answers from the knowledge base (T-4040c, AIC-11, ADR-080)."""
import logging

from django.utils import timezone

from apps.markets.services import org_country

from ._tools_context import _ctx_org

logger = logging.getLogger(__name__)

INSTRUCTION = (
    'Answer only from these passages. After each fact put its ref, e.g. [K1], and end with a line '
    '"Sources: K1 <title>, …". If the passages do not answer the question, say you do not have that '
    'information. If a passage has possibly_outdated=true, say the information may be out of date. '
    'For legal or tax matters add: "Consult a registered lawyer or certified professional for final advice."'
)


def get_market_info(question: str, topic: str = '', market: str = '') -> dict:
    """
    Look up facts about buying, selling or renting property in the user's market: taxes, fees,
    the transfer or registration process, documents, rules, and this organization's own FAQs and
    projects. Returns passages with refs to cite. Not for finding or describing listings
    (use search_listings or get_listing) and not for calculations (use the calculators).

    Args:
        question: The user's question in their own words
        topic: Optional short topic, e.g. 'capital gains tax' or 'transfer process'
        market: Two-letter country code, only if the user asked about another country
    """
    from apps.ai import knowledge_store as K
    org = _ctx_org.get()
    code = (market or '').strip().upper() or org_country(org)
    query = f'{topic.strip()}: {question.strip()}' if topic and topic.strip() else question
    try:
        hits, mode = K.retrieve(query, market=code, organization=org)
    except Exception:
        logger.exception('get_market_info: retrieval failed')
        return {'found': False, 'market': code,
                'message': 'The knowledge base is not available right now. Say so; do not answer from memory.'}
    if not hits:
        return {'found': False, 'market': code,
                'message': 'No information on this in the knowledge base. Say you do not have it; do not guess.'}
    today = timezone.localdate()
    passages, citations = [], []
    for i, hit in enumerate(hits, 1):
        c, ref = hit.chunk, f'K{i}'
        cite = {'ref': ref, 'title': c.title, 'section': c.section,
                'effective_date': c.effective_date.isoformat() if c.effective_date else None,
                'possibly_outdated': hit.possibly_outdated(today),
                'scope': 'organization' if c.organization_id else 'market'}
        citations.append(cite)
        passages.append({**cite, 'text': c.content})
    return {'found': True, 'market': code, 'retrieval': mode, 'passages': passages,
            'citations': citations, 'instruction': INSTRUCTION}
