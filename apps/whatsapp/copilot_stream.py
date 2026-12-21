"""
AI Co-Pilot streaming — intent extraction and recommendation building for live agent sessions.

CopilotIntentExtractor  — lightweight keyword + IntentClassifier-based intent detection
CopilotRecommendationEngine — builds up to 4 recommendation types per inbound message
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# Keywords that trigger legal_flag=True
_LEGAL_KEYWORDS = frozenset([
    'title deed', 'noc', 'no objection', 'freehold', 'leasehold',
    'ownership document', 'registry', 'allotment letter', 'possession letter',
    'transfer', 'legal', 'court', 'dispute', 'mortgage', 'encumbrance',
])

# Keywords that trigger tax sheet recommendation
_TAX_KEYWORDS = frozenset([
    'tax', 'cgt', 'wht', 'capital gains', 'withholding', 'fbr',
    'stamp duty', 'transfer fee',
])

# Bedroom extraction pattern (e.g. "3 bed", "2-bedroom", "4BHK")
_BED_RE = re.compile(r'\b(\d)\s*(?:bed|br|bedroom|bhk)\b', re.IGNORECASE)


# ── Dataclasses ───────────────────────────────────────────────────────────────

@dataclass
class CopilotIntent:
    intent:      str
    keywords:    list[str] = field(default_factory=list)
    unit_config: Optional[str] = None   # e.g. "3bed"
    legal_flag:  bool = False
    confidence:  float = 0.0


@dataclass
class RecommendationItem:
    type:    str    # 'inventory_card' | 'doc_link' | 'tax_sheet' | 'ai_response'
    payload: dict


# ── CopilotIntentExtractor ────────────────────────────────────────────────────

class CopilotIntentExtractor:
    """
    Lightweight intent extraction for copilot recommendations.
    Uses keyword matching + the existing IntentClassifier (no extra LLM call).
    Fail-open: returns unknown intent on any exception.
    """

    @staticmethod
    def extract(message_text: str, session_context: dict | None = None) -> CopilotIntent:
        try:
            text_lower = message_text.lower()

            # Legal flag
            legal_flag = any(kw in text_lower for kw in _LEGAL_KEYWORDS)

            # Keyword list
            found_keywords = [kw for kw in _TAX_KEYWORDS if kw in text_lower]

            # Bedroom extraction
            bed_match = _BED_RE.search(message_text)
            unit_config = f"{bed_match.group(1)}bed" if bed_match else None

            # Intent via existing classifier
            from apps.ai.service import IntentClassifier
            history = (session_context or {}).get('history', [])
            result = IntentClassifier.classify(message_text, history)

            return CopilotIntent(
                intent=result.intent,
                keywords=found_keywords,
                unit_config=unit_config,
                legal_flag=legal_flag,
                confidence=result.confidence,
            )
        except Exception:
            logger.warning('CopilotIntentExtractor.extract failed', exc_info=True)
            return CopilotIntent(intent='unknown', confidence=0.0)


# ── CopilotRecommendationEngine ───────────────────────────────────────────────

class CopilotRecommendationEngine:
    """
    Builds a list of RecommendationItems from a CopilotIntent.
    All four sources are fail-open — a single source failure returns [] for that source.
    """

    @staticmethod
    def build_recommendations(
        intent: CopilotIntent,
        session,
        org,
        message_text: str = '',
    ) -> list[RecommendationItem]:
        """FBG-153: ``message_text`` is the client's latest message; the reply is drafted from it and the
        conversation, never from the intent's name alone."""
        results: list[RecommendationItem] = []

        # ── Source 1: Inventory cards ─────────────────────────────────────────
        try:
            results.extend(CopilotRecommendationEngine._inventory_cards(intent, org, session))
        except Exception:
            logger.warning('CopilotRecommendationEngine: inventory_cards failed', exc_info=True)

        # ── Source 2: Tax sheet ───────────────────────────────────────────────
        try:
            if set(intent.keywords) & _TAX_KEYWORDS:
                tax = CopilotRecommendationEngine._tax_sheet(session, org)
                if tax:
                    results.append(tax)
        except Exception:
            logger.warning('CopilotRecommendationEngine: tax_sheet failed', exc_info=True)

        # ── Source 3: AI response suggestion ─────────────────────────────────
        try:
            ai_item = CopilotRecommendationEngine._ai_response(intent, session, org, message_text)
            if ai_item:
                results.append(ai_item)
        except Exception:
            logger.warning('CopilotRecommendationEngine: ai_response failed', exc_info=True)

        # ── Source 4: Doc links (legal) ───────────────────────────────────────
        try:
            if intent.legal_flag:
                results.extend(CopilotRecommendationEngine._doc_links(session, org))
        except Exception:
            logger.warning('CopilotRecommendationEngine: doc_links failed', exc_info=True)

        return results

    # ── Private sources ───────────────────────────────────────────────────────

    @staticmethod
    def _inventory_cards(intent: CopilotIntent, org, session=None) -> list[RecommendationItem]:
        """FBG-153: the organization's published listings that match the client's search in this
        conversation (the criteria the assistant last searched with), best first. No search, no cards."""
        from apps.conversations.models import ConversationState
        from apps.properties import criteria as C
        from apps.properties import listing_search as S
        from apps.properties.public_listings import safe_images
        from django.db.models import prefetch_related_objects
        if org is None or session is None:
            return []
        from apps.ai.confirmation import conversation_key
        state = ConversationState.objects.filter(conversation__key=conversation_key(session.phone, org),
                                                 conversation__is_open=True).first()
        raw = dict(state.active_criteria or {}) if state is not None else {}
        if not raw:
            return []
        raw.pop('missing_required', None)
        try:
            crit, _ = C.prepare(C.parse(raw))
        except (C.CriteriaInvalid, C.LocationAmbiguous):
            return []
        if crit.missing_required and 'location' in crit.missing_required:
            return []
        found = S.execute(crit, viewer_org=org, limit=20, with_relaxations=False)
        hits = [h for h in found.hits if h.listing.organization_id == org.pk][:3]
        prefetch_related_objects([h.listing for h in hits], safe_images())
        items = []
        for h in hits:
            prop = h.listing
            first = prop.public_images[0] if getattr(prop, 'public_images', None) else None
            items.append(RecommendationItem(
                type='inventory_card',
                payload={
                    'property_id':   str(prop.id),
                    'title':         prop.title,
                    'status':        prop.status,
                    'bedrooms':      prop.bedrooms,
                    'price':         None if prop.price_on_request else prop.price,
                    'price_type':    prop.price_type,
                    'currency':      prop.currency,
                    'area_sqm':      float(prop.size_m2) if prop.size_m2 else None,
                    'thumbnail_url': (first.thumbnail or first.image).url if first and (first.thumbnail or first.image)
                                     else None,
                    'match_score':   h.score,
                    'reasons':       h.reasons,
                    'reason_codes':  h.reason_codes,
                    'basis':         'conversation_search',
                },
            ))
        return items

    @staticmethod
    def _tax_sheet(session, org) -> Optional[RecommendationItem]:
        # KI-121: leads have no phone or budget field; this lookup always failed before.
        from apps.leads.models import Lead
        from apps.markets.services import currency_for_country
        lead = Lead.objects.filter(
            user=session.user_id, organization=org,
        ).order_by('-created_at').first() if session.user_id else None
        budget = lead and (lead.budget_max or lead.budget_min)
        currency = currency_for_country(org.country)
        if not budget or (lead.budget_currency or '') != currency:
            return None              # no sheet on a made-up 0, or on a budget in another currency
        side = 'seller' if lead.intent == Lead.Intent.SELL else 'buyer'      # FBG-153: whose tax it is

        try:
            from apps.markets.registry import get_tax_calculator
            calc = get_tax_calculator(org.country)
            if not calc.supported:
                return None
            result = calc.calculate_withholding_tax(budget, filer_status='filer', side=side)
            breakdown = result.breakdown or {}
            return RecommendationItem(
                type='tax_sheet',
                payload={
                    'wht_amount':    result.wht_amount,
                    'cgt_amount':    getattr(result, 'cgt_amount', 0),
                    'effective_rate': result.effective_rate,
                    'breakdown':     breakdown,
                    # FBG-153: what the figures are in, for whom and from where
                    'currency':      currency,
                    'side':          side,
                    'amount':        budget,
                    'amount_source': 'lead_budget',
                    'filer_status':  'filer',
                    'filer_status_source': 'assumed',
                    'source':        {'country': org.country, 'section': breakdown.get('section'),
                                      'rules_as_of': breakdown.get('rules_as_of')},
                },
            )
        except Exception:
            logger.warning('CopilotRecommendationEngine._tax_sheet failed', exc_info=True)
            return None

    @staticmethod
    def _ai_response(intent: CopilotIntent, session, org, message_text: str = '') -> Optional[RecommendationItem]:
        """FBG-153: a reply drafted from the client's message and the recent conversation (the
        ``suggest-replies`` prompt). When the model fails there is no item: the fallback text the assistant
        sends clients must never be offered to the agent as a reply."""
        if not (message_text or '').strip():
            return None
        try:
            from apps.ai import llm
            from apps.whatsapp.control import session_lead
            from apps.whatsapp.history import session_log
            rows = list(session_log(session).order_by('-created_at').values('direction', 'body')[:6])[::-1]
            recent = '\n'.join(f"{'Client' if r['direction'] == 'inbound' else 'Agent'}: {r['body'] or ''}"
                               for r in rows)
            lead = session_lead(session)
            raw = llm.complete('lead.suggest_replies', {
                'status': getattr(lead, 'status', '') or 'new', 'city': getattr(lead, 'city_interest', '') or 'unknown',
                'budget_max': getattr(lead, 'budget_max', None) or '?', 'recent': recent,
                'last_inbound': message_text[:1000],
            }, country=getattr(org, 'country', None), organization=org,
                interaction_type='reply_suggest', max_tokens=300, temperature=0.4).text
            suggestions = llm.parse_json(raw)
            if not isinstance(suggestions, list):
                return None
            suggestions = [str(x).strip() for x in suggestions if str(x).strip()][:3]
            if suggestions:
                return RecommendationItem(
                    type='ai_response',
                    payload={'suggested_reply': suggestions[0], 'alternatives': suggestions[1:],
                             'confidence': intent.confidence},
                )
        except Exception:
            logger.warning('CopilotRecommendationEngine._ai_response failed', exc_info=True)
        return None

    @staticmethod
    def _doc_links(session, org=None) -> list[RecommendationItem]:
        """FBG-153 (KI-121): the client's own scanned documents (by account or phone), linked to no request
        or to one of this organization's listings. Errors are logged, not hidden."""
        from django.db.models import Q

        from apps.verification.models import DocumentScan
        if org is None or not (session.user_id or session.phone):
            return []
        mine = Q(phone=session.phone) if session.phone else Q(pk__in=[])
        if session.user_id:
            mine |= Q(user_id=session.user_id)
        scans = (DocumentScan.objects.filter(mine)
                 .filter(Q(verification__isnull=True) | Q(verification__property__organization=org))
                 .order_by('-created_at')[:3])
        return [RecommendationItem(type='doc_link', payload={
            'document_id': str(scan.id), 'title': scan.get_document_type_display(),
            'doc_type': scan.document_type, 'status': scan.status, 'review_status': scan.review_status,
            'created_at': scan.created_at.isoformat()}) for scan in scans]
