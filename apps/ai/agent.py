"""
RealTron AI Agent — the core intelligence of the platform.

Architecture:
- Backend-agnostic: uses AIBackend abstraction (Gemini or Ollama)
- Conversation history in Postgres with a Redis window (apps.conversations, T-2020)
- Real estate domain knowledge embedded in system prompt
- Switch backend via AI_BACKEND env var: 'gemini' | 'local'
"""
import logging
import time

from apps.ai.backends import get_backend
from apps.verification.ai import detect_doc_type, ocr_prompt, parse_ocr_response, format_doc_summary

logger = logging.getLogger(__name__)


class RealTronAgent:

    def __init__(self):
        self._backend = None

    def _get_backend(self):
        from apps.ai.llm import provider_order
        configured = provider_order()[0]
        if self._backend is None or getattr(self._backend, 'name', '') != configured:
            self._backend = get_backend()
            logger.info(f"RealTronAgent using backend: {self._backend.label}")
        return self._backend

    # ─── Public interface ─────────────────────────────────────────────────────

    def _get_specs(self, organization=None) -> list:
        """Enabled tools (feature flags, market) from the registry (T-2010)."""
        from apps.ai.tool_registry import enabled_tools
        return enabled_tools(market=getattr(organization, 'country', None))

    def _get_tools(self, tool_module=None) -> list:
        """The enabled tool functions (compatibility view of ``_get_specs``)."""
        return [spec.fn for spec in self._get_specs()]

    def chat(self, phone: str, message: str, user=None, organization=None,
             extra_context: str = '', interactive: bool = True) -> str:
        """
        Process a WhatsApp text message. Returns the agent's reply.

        extra_context — optional string appended to the system prompt.
        Populated by AIServiceManager with dynamic org/lead/market context.
        interactive — False when the reply is not shown to the user (copilot,
        voice, evals): side-effect tools are then not offered (T-2012).
        """
        from apps.ai import llm
        if not llm.any_configured(organization):           # T-1120: any provider in AI_PROVIDER_ORDER
            return (
                "AI service is not configured yet.\n"
                "Please ask the admin to set the Gemini API key in System Setup.\n\n"
                "Get a free key at: aistudio.google.com"
            )

        from apps.ai import tools as tool_module, tracing

        tool_module.set_context(user, phone, org=organization, message=message,
                                interactive=interactive)

        # Greetings get an instant structured reply — no model call needed
        if self._is_greeting(message):
            return self._greeting_reply(message)

        from apps.ai.knowledge import AGENT_SYSTEM
        from apps.ai.prompts import Rendered

        base = AGENT_SYSTEM.render()
        system_prompt = Rendered(f"{base.text}\n\n{extra_context}" if extra_context else base.text,
                                 AGENT_SYSTEM)

        history = self._load_history(phone, organization)
        start   = time.time()
        tools   = [s for s in self._get_specs(organization)
                   if interactive or not s.requires_confirmation]

        result = None
        try:
            result = llm.chat(message, history, tools, system_prompt, user=user, log=False,
                              organization=organization)
            reply = result.text
            tracing.note_llm(result)
        except Exception as exc:
            tracing.note(error=type(exc).__name__[:80])
            logger.error(f"Backend chat failed phone={phone}: {exc}", exc_info=True)
            reply = self._error_reply()

        self._log(user, message, reply, int((time.time() - start) * 1000), result, organization)
        return reply

    def chat_with_image(self, phone: str, image_bytes: bytes, mime_type: str,
                        caption: str = '', user=None, organization=None) -> str:
        """Process an image/document message through the agent."""
        from apps.ai import kill_switch, llm
        if kill_switch.is_stopped(organization):
            return kill_switch.paused_reply(caption)
        if not llm.any_configured(organization):
            return "AI service not configured. Please set the Gemini API key in System Setup."

        from apps.ai import tools as tool_module
        import apps.ai.knowledge  # noqa: F401 — registers agent.image

        tool_module.set_context(user, phone, org=organization)

        try:
            reply = llm.vision('agent.image', image_bytes, mime_type,
                               {'caption': caption or 'User sent a property-related image.'},
                               country=getattr(organization, 'country', None), organization=organization, user=user,
                               interaction_type='ocr').text
        except llm.FeatureUnsupported:         # ADR-115: say so; another photo would not help
            reply = "I can't read photos here. Please describe in text what you need help with."
        except Exception as exc:
            logger.error(f"Image analysis failed: {exc}")
            reply = "Unable to analyze the image right now. Please describe what you need help with."

        self._record_media(phone, organization, user, f"[image: {caption or 'no caption'}]", reply)
        return reply

    def verify_document_image(self, phone: str, image_bytes: bytes, mime_type: str,
                               caption: str = '', user=None, organization=None) -> str:
        """
        Specialized document OCR flow.
        Detects document type, extracts fields, flags issues, saves to DocumentScan.
        """
        from apps.ai import kill_switch
        if kill_switch.is_stopped(organization):
            return kill_switch.paused_reply(caption)
        from apps.markets.services import org_country as _org_country
        org_country = _org_country(organization)
        doc_type = detect_doc_type(caption, org_country=org_country)
        prompt   = ocr_prompt(doc_type, caption, org_country=org_country)

        from apps.ai import llm
        try:                                         # KI-059: provider failover + prompt provenance
            raw_ocr = llm.vision('document.ocr.whatsapp', image_bytes, mime_type, {'guidance': prompt},
                                 country=org_country, organization=organization, user=user).text
        except llm.FeatureUnsupported:               # ADR-115
            return "I can't read documents here. Please type the details, or ask for an agent to help you."
        except Exception as exc:
            logger.error(f"Document OCR failed: {exc}")
            return (
                "I couldn't read this document right now.\n"
                "Please ensure the image is clear and well-lit, then try again."
            )

        if not raw_ocr or len(raw_ocr.strip()) < 20:
            return (
                "The document image is too blurry or unclear to read.\n"
                "Please send a clearer photo with good lighting."
            )

        result   = parse_ocr_response(raw_ocr, doc_type)
        summary  = format_doc_summary(result, doc_type, org_country=org_country)

        # Save to DB
        try:
            from apps.verification.models import DocumentScan
            DocumentScan.objects.create(
                user=user,
                phone=phone,
                document_type=doc_type,
                owner_name=result.get('owner_name', ''),
                cnic_number=result.get('cnic', ''),
                property_address=result.get('address', ''),
                area=result.get('area', ''),
                registration_number=result.get('registration_number', ''),
                issue_date=result.get('date', ''),
                authority=result.get('authority', ''),
                extracted_fields=result,
                red_flags=result.get('flags', []),
                confidence=result.get('confidence', 'LOW'),
                raw_ocr=raw_ocr,
                whatsapp_summary=summary,
                status='suspicious' if result.get('flags') else 'clean',
                field_confidence=result.get('field_confidence', {}),   # T-4070; review_status starts pending
            )
        except Exception as exc:
            logger.error(f"DocumentScan save failed: {exc}")

        self._record_media(phone, organization, user, f"[document: {caption or doc_type}]", summary)
        return summary

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str) -> str:
        """
        Transcribe a voice message.
        Primary: uses the configured backend (Gemini supports audio; Ollama does not).
        Fallback: if the primary backend can't transcribe, tries Gemini directly
        (works even when AI_BACKEND=local, as long as GEMINI_API_KEY is set).
        """
        try:
            result = self._get_backend().transcribe_audio(audio_bytes, mime_type)
            if result:
                return result
        except Exception as exc:
            logger.error(f"Primary backend audio transcription failed: {exc}")

        # Primary backend returned '' (Ollama) or failed — try Gemini as fallback
        try:
            from apps.config.services import SystemConfigService
            from django.conf import settings as _s
            gemini_key = SystemConfigService.get('gemini_api_key') or _s.GEMINI_API_KEY
            if gemini_key:
                from apps.ai.backends.gemini import GeminiBackend
                fallback = GeminiBackend()
                result = fallback.transcribe_audio(audio_bytes, mime_type)
                if result:
                    logger.info("Audio transcribed via Gemini fallback")
                    return result
        except Exception as exc:
            logger.error(f"Gemini fallback transcription failed: {exc}")

        return ''

    def clear_history(self, phone: str, org=None):
        from apps.conversations import store
        store.reset(phone, org)

    # ─── History (apps.conversations, T-2020) ─────────────────────────────────

    def _load_history(self, phone: str, org=None) -> list:
        from apps.conversations import store
        return store.window(store.find(phone, org))

    @staticmethod
    def _record_media(phone: str, org, user, text: str, reply: str):
        from apps.conversations import store
        store.add_exchange(phone, org, user, text, reply)

    # ─── Greeting detection ───────────────────────────────────────────────────

    _GREETINGS = {
        'hi', 'hello', 'hey', 'helo', 'hii', 'hiii',
        'aoa', 'aoa!', 'salam', 'salaam', 'slam',
        'assalam o alaikum', 'assalamualaikum', 'assalam', 'as salam',
        'walaikum assalam', 'wa alaikum assalam',
        'good morning', 'good afternoon', 'good evening', 'good night',
        'start', 'help',
    }

    @classmethod
    def _is_greeting(cls, message: str) -> bool:
        return message.strip().lower().rstrip('!?.') in cls._GREETINGS

    @staticmethod
    def _greeting_reply(message: str) -> str:
        from apps.config.services import SystemConfigService
        features = SystemConfigService.get_features()

        text = message.strip().lower().rstrip('!?.')
        urdu_greetings = {'aoa', 'salam', 'salaam', 'slam', 'assalam o alaikum',
                          'assalamualaikum', 'assalam', 'as salam'}

        EN_LINES = {
            'feature_property_search':       "🔍 *Property Search* — Search listings by city, area, size & budget",
            'feature_property_listing':      "📋 *List Your Property* — Sell or rent via WhatsApp",
            'feature_tax_advice':            "💰 *Tax Advice* — advance tax (236C/236K), CGT, rental tax",
            'feature_loan_eligibility':      "🏦 *Loan Eligibility* — Apna Ghar scheme & bank financing",
            'feature_scam_check':            "🛡️ *Scam/Fraud Check* — Verify any deal or agent",
            'feature_document_verification': "📄 *Document Verification* — Send a photo of any property paper",
            'feature_talk_to_agent':         "🤝 *Talk to an Agent* — Connect with a verified local agent",
            'feature_deal_lock':             "🔒 *Deal Lock* — Reserve a property with a token payment",
            'feature_property_audit':        "📊 *Property Audit* — Full risk & investment report (PDF)",
        }
        UR_LINES = {
            'feature_property_search':       "🔍 *Property Search* — City, area, size aur budget ke mutabiq listings",
            'feature_property_listing':      "📋 *Property Listing* — Apni property list karein buyers ke liye",
            'feature_tax_advice':            "💰 *Tax Advice* — advance tax, CGT, rental tax",
            'feature_loan_eligibility':      "🏦 *Loan Eligibility* — Apna Ghar scheme aur bank financing",
            'feature_scam_check':            "🛡️ *Scam/Fraud Check* — Kisi bhi deal ka risk check karein",
            'feature_document_verification': "📄 *Document Check* — Property papers ki photo bhejein",
            'feature_talk_to_agent':         "🤝 *Agent se Baat* — Verified agent se connect karein",
            'feature_deal_lock':             "🔒 *Deal Lock* — Token de kar property reserve karein",
            'feature_property_audit':        "📊 *Property Audit* — Detailed risk aur investment report",
        }

        if text in urdu_greetings:
            lines = '\n'.join(
                f"{i+1}. {line}"
                for i, (k, line) in enumerate(UR_LINES.items())
                if features.get(k, True)
            )
            return (
                "Wa Alaikum Assalam! 🙏\n\n"
                "Main *RealTron AI* hoon — aapka AI-powered real estate assistant.\n\n"
                "Main aapki in chezon mein madad kar sakta hoon:\n\n"
                f"{lines}\n\n"
                "Aap kya dhundh rahe hain? 🏠"
            )

        lines = '\n'.join(
            f"{i+1}. {line}"
            for i, (k, line) in enumerate(EN_LINES.items())
            if features.get(k, True)
        )
        return (
            "Hello! 👋 Welcome to *RealTron AI* — your AI-powered real estate assistant.\n\n"
            "Here's what I can help you with:\n\n"
            f"{lines}\n\n"
            "What are you looking for today? 🏠"
        )

    # ─── Error handling ───────────────────────────────────────────────────────

    @staticmethod
    def _error_reply() -> str:
        return (
            "AI service is temporarily unavailable. Please try again in a few minutes.\n\n"
            "For urgent help: type *menu* to see what I can do."
        )

    # ─── Logging ──────────────────────────────────────────────────────────────

    def _log(self, user, message: str, reply: str, response_ms: int, result=None, organization=None):
        try:
            from apps.ai.llm import log_organization
            from apps.ai.models import AIInteraction
            from apps.ai.usage import current_usage
            usage = current_usage()
            AIInteraction.objects.create(
                user=user, organization_id=log_organization(organization),
                interaction_type='chat',                              # KI-020
                model_used=(result.model if result else 'unknown')[:50],
                provider=result.provider if result else '',
                own_provider=bool(result and result.own),
                **(result.prompt.ref if result and result.prompt else {}),
                prompt_tokens=usage.tokens_in,
                response_tokens=usage.tokens_out,
                response_ms=response_ms,
                input_data={'message': message[:300]},
                output_data={'reply': reply[:300],
                             **({'tool_calls': result.tool_calls, 'steps': result.steps}
                                if result is not None and result.tool_calls is not None else {})},
            )
        except Exception:
            pass


# Module-level singleton
_agent_instance = None


def get_agent() -> RealTronAgent:
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = RealTronAgent()
    return _agent_instance
