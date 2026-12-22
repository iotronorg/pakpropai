"""
WhatsApp message router.
Receives parsed webhook payloads, routes to RealTronAgent, sends replies.

The FSM/keyword logic is replaced entirely by the AI agent — it handles
all conversation flows, tool use, and context natively.
"""
import logging
import re
import unicodedata

from django.utils import timezone
from apps.core.metrics import whatsapp_messages_total

# ── Prompt injection sanitization ─────────────────────────────────────────────

_INJECTION_PATTERNS = re.compile(
    r'(ignore\s+(all\s+)?(previous|prior|above)\s+instructions?'
    r'|you\s+are\s+now\s+'
    r'|new\s+instructions?:'
    r'|system\s*:'
    r'|assistant\s*:'
    r'|<\s*/?(?:system|instructions?|prompt)\s*>'
    r'|act\s+as\s+(if\s+you\s+are|a\s+)'
    r'|pretend\s+(you\s+are|to\s+be)'
    r'|disregard\s+(all|your)\s+'
    r'|your\s+(true|real|actual)\s+(purpose|role|instructions?)'
    r'|forget\s+(all\s+)?previous\s+'
    r'|do\s+anything\s+now'
    r'|dan\s+mode)',
    re.IGNORECASE,
)

_MAX_TEXT_LEN = 2000


def _sanitize(text: str) -> str:
    """
    Strip control chars, null bytes, zero-width unicode, and obvious injection phrases.
    Returns clean text or raises ValueError if the message is a clear injection attempt.
    """
    # Remove null bytes and control characters (keep newlines and tabs)
    text = ''.join(
        ch for ch in text
        if ch in ('\n', '\t') or (not unicodedata.category(ch).startswith('C'))
    )
    # Collapse excessive whitespace runs
    text = re.sub(r'[ \t]{4,}', '   ', text)
    # Truncate
    text = text[:_MAX_TEXT_LEN]
    # Detect injection attempts
    if _INJECTION_PATTERNS.search(text):
        raise ValueError("Prompt injection attempt detected.")
    return text.strip()

from apps.users.models import User
from .client import get_wa_client
from .models import WhatsAppSession

logger = logging.getLogger(__name__)


class MessageRouter:

    @classmethod
    def _resolve_org(cls, phone_number_id: str):
        """Return the active Organization that owns this WA phone_number_id, or None."""
        try:
            from .numbers import org_for_number           # FBG-070: confirmed numbers only
            return org_for_number(phone_number_id)
        except Exception:
            return None

    @classmethod
    def route(cls, message_data: dict, phone: str, phone_number_id: str = ''):
        org  = cls._resolve_org(phone_number_id)
        user, _ = User.objects.get_or_create(
            phone=f"+{phone}", defaults={'is_active': True}
        )
        # One session per person and number: a chat with one organization (or the platform)
        # never takes over the mode, handoff or inbox of a chat with another (owner 2026-12-09).
        session_db = (WhatsAppSession.objects.filter(phone=phone, organization=org)
                      .order_by('-last_message_at').first()
                      or WhatsAppSession.objects.create(phone=phone, user=user, organization=org))
        platform = org is None                       # the platform's own number: the concierge answers
        session_db.user = user
        session_db.message_count += 1
        session_db.last_message_at = timezone.now()
        session_db.last_inbound_at = session_db.last_message_at        # FBG-016: opens the 24 h window
        session_db.save(update_fields=['user', 'message_count', 'last_message_at', 'last_inbound_at'])

        from . import automation
        notices = automation.auto_replies(org)             # FBG-066: off → no automatic answers

        # Deactivated clients cannot use the service.
        if not user.is_active:
            if notices:
                cls._send_and_log(
                    phone,
                    "⛔ Your account has been suspended. Please contact support for assistance.",
                    session_db,
                    org=org,
                )
            return

        # Non-client roles (agent, developer, admin) use the web dashboard.
        # If they message the bot, redirect them and stop processing.
        if user.role != 'client':
            if notices:
                cls._send_and_log(
                    phone,
                    (
                        "👋 Hi! Your account has dashboard access.\n\n"
                        "Please use the *RealTron AI dashboard* to manage your "
                        "listings, leads, and settings.\n\n"
                        "This WhatsApp number is for property buyers and clients only."
                    ),
                    session_db,
                    org=org,
                )
            return

        # Every WhatsApp client interaction with an organization's number registers the user
        # as that organization's lead. The platform number creates no lead (owner 2026-12-09):
        # only an enquiry the person confirmed reaches a lister.
        lead = None
        try:
            if platform:
                raise LookupError('platform number')
            from apps.leads.utils import upsert_lead
            from apps.leads.models import Lead
            upsert_lead(user, '', organization=org)
            lead = Lead.objects.filter(user=user, organization=org).order_by('-created_at').first()
        except LookupError:
            pass
        except Exception:
            logger.warning('lead upsert failed for phone=%s', phone, exc_info=True)

        # Detect Business Directory click-to-chat entry signals.
        if lead:
            try:
                from .discovery_engine import DirectoryEntryHandler
                DirectoryEntryHandler.handle(message_data, session_db, lead)
            except Exception:
                logger.warning("DirectoryEntryHandler failed for phone=%s", phone, exc_info=True)

        from .interactive import as_text
        message_data = as_text(message_data)        # FBG-012: button/list replies read as text
        msg_type = message_data.get('type', 'text')
        whatsapp_messages_total.labels(message_type=msg_type, direction='inbound').inc()

        # ── BLOCKED (AML): return canned reply, no AI, no agent ──────────────
        if session_db.conversation_mode == WhatsAppSession.ConversationMode.BLOCKED:
            if not notices:
                return
            cls._send_and_log(
                phone,
                "Your account access has been suspended pending compliance review. "
                "Please contact support for assistance.",
                session_db,
                org=org,
            )
            return

        # ── STOP / START (FBG-043) ──────────────────────────────────────────
        if msg_type == 'text':
            from . import optout
            kind = optout.keyword(message_data.get('text', {}).get('body', ''))
            if kind == 'stop' or (kind == 'start' and session_db.opted_out_at is not None):
                cls._close_confirmation(phone, org)
                cls._log_inbound(message_data, session_db, message_data['text']['body'], msg_type)
                optout.apply(session_db, user, kind)
                cls._send_and_log(phone, optout.reply(kind, getattr(org, 'country', None)), session_db, org=org)
                return

        # ── AGENT_MANAGED: broadcast to agent room, skip LLM entirely ─────────
        if session_db.conversation_mode == WhatsAppSession.ConversationMode.AGENT_MANAGED:
            cls._close_confirmation(phone, org)
            _raw_body = message_data.get('text', {}).get('body', '') or f'[{msg_type}]'
            if org is not None:                      # platform staff read the inbox; there is no agent room
                cls._broadcast_to_agent_room(message_data, session_db, org, msg_type)
            cls._log_inbound(message_data, session_db, _raw_body, msg_type)
            if getattr(session_db, 'copilot_active', False):
                from apps.whatsapp.tasks import process_copilot_recommendations
                process_copilot_recommendations.delay(session_id=str(session_db.id))
            return

        # ── AI off for the organization or the person (FBG-066, FBG-083): wait for the team ──
        if not automation.ai_replies(org, user):
            cls._wait_for_team(message_data, phone, session_db, org, msg_type)
            return

        # ── Resolve message text ───────────────────────────────────────────
        if msg_type == 'audio':
            from apps.config.services import SystemConfigService
            if not SystemConfigService.get_features().get('feature_voice_messages', True):
                cls._send_and_log(
                    phone,
                    "Voice messages are not supported at the moment. Please type your message.\n"
                    "Voice messages kay liye support abhi available nahi — please type karein.",
                    session_db,
                    org=org,
                )
                return
            from apps.ai import kill_switch
            if kill_switch.is_stopped(org):          # T-2070: no speech-to-text either
                cls._close_confirmation(phone, org)
                cls._log_inbound(message_data, session_db, '[voice]', msg_type)
                cls._send_and_log(phone, kill_switch.paused_reply(), session_db, org=org)
                return
            text = cls._transcribe_voice(message_data, phone, org=org)
            if not text:
                # Transcription failed (unsupported backend or download error).
                # Route a generic prompt to the AI so the user still gets a useful reply
                # rather than a dead-end error message.
                text = (
                    "The user sent a voice message but it could not be transcribed. "
                    "Apologize briefly, say that you cannot listen to voice messages right now, "
                    "and ask them to type their question instead. "
                    "Keep it short and bilingual (English + Urdu)."
                )
            display_body = f"[voice] {text}"

        elif msg_type == 'image':
            caption = message_data.get('image', {}).get('caption', '')
            if platform and not cls._names_listing(caption):     # the concierge reads no photos
                cls._close_confirmation(phone, org)
                cls._log_inbound(message_data, session_db, caption or '[image]', msg_type)
                cls._send_and_log(phone, cls._platform_document_reply(), session_db, org=org)
                return
            image_bytes, mime = (b'', '') if platform else cls._download_media(
                message_data.get('image', {}).get('id'),
                message_data.get('image', {}).get('mime_type', 'image/jpeg'),
                org=org,
            )
            if image_bytes:
                cls._close_confirmation(phone, org)
                from .sessions import SessionManager as _SM
                _sess = _SM.get(phone)
                if _sess.get('state') == 'LISTING_PHOTOS':
                    reply = cls._handle_listing_photo(phone, image_bytes, mime, user, _sess)
                else:
                    reply = cls._handle_image(phone, image_bytes, mime, caption, user, org)
                cls._send_and_log(phone, reply, session_db, org=org)
                cls._log_inbound(message_data, session_db, caption or '[image]', msg_type)
                return
            text = caption or "I received an image but couldn't download it."
            display_body = text

        elif msg_type == 'document':
            caption = message_data.get('document', {}).get('caption', '')
            if platform and not cls._names_listing(caption):     # the concierge reads no documents
                cls._close_confirmation(phone, org)
                cls._log_inbound(message_data, session_db, caption or '[document]', msg_type)
                cls._send_and_log(phone, cls._platform_document_reply(), session_db, org=org)
                return
            doc_bytes, mime = (b'', '') if platform else cls._download_media(
                message_data.get('document', {}).get('id'),
                message_data.get('document', {}).get('mime_type', 'application/pdf'),
                org=org,
            )
            if doc_bytes and mime.startswith('image/'):
                cls._close_confirmation(phone, org)
                reply = cls._handle_image(phone, doc_bytes, mime, caption, user, org)
                cls._send_and_log(phone, reply, session_db, org=org)
                cls._log_inbound(message_data, session_db, caption or '[document]', msg_type)
                return
            if doc_bytes:
                refusal = cls._document_refusal(doc_bytes, mime)        # KI-058: sniff + inspect PDFs
                if refusal:
                    cls._send_and_log(phone, refusal, session_db, org=org)
                    cls._log_inbound(message_data, session_db, caption or '[document]', msg_type)
                    return
            text = caption or "I received a document."
            display_body = text

        elif msg_type == 'location':
            loc = message_data.get('location', {})
            lat = loc.get('latitude')
            lon = loc.get('longitude')
            if lat is not None and lon is not None and org is not None and lead is not None:
                try:
                    from .discovery_engine import GeoContextResolver
                    nearby = GeoContextResolver.resolve(float(lat), float(lon), org, lead, session_db)
                    count  = nearby.count()
                    city   = session_db.context.get('geo', {}).get('city') or 'your area'
                    text   = (
                        f"[System: User dropped a location pin at lat={lat}, lon={lon}. "
                        f"Resolved city: {city}. {count} active properties match nearby. "
                        f"Property IDs: {list(nearby.values_list('id', flat=True)[:5])}. "
                        f"Present relevant nearby listings naturally.]"
                    )
                except Exception:
                    logger.warning("GeoContextResolver failed for phone=%s", phone, exc_info=True)
                    text = "[User dropped a location pin. Ask what area they are interested in.]"
            else:
                text = "[User dropped a location pin. Ask what area they are interested in.]"
            display_body = '[location pin]'

        else:
            raw_text = message_data.get('text', {}).get('body', '').strip()
            try:
                text = _sanitize(raw_text)
            except ValueError:
                cls._close_confirmation(phone, org)
                logger.warning("Injection attempt from %s: %d characters", phone, len(raw_text))   # QA-BE-028: no message text
                # QA-BE-064: ordinary text can match ("Security system: yes"); the AI does not read it, the team can.
                cls._log_inbound(message_data, session_db, raw_text.replace('\x00', '')[:_MAX_TEXT_LEN], msg_type)
                cls._send_and_log(
                    phone,
                    "I can't process that message. Please ask about properties, verification, or tax advice.",
                    session_db,
                    org=org,
                )
                return
            display_body = text

        if not text:
            return

        cls._log_inbound(message_data, session_db, display_body, msg_type)

        # ── Hard reset commands (bypass agent) ────────────────────────────
        text_lower = text.lower().strip()
        if text_lower in ('reset', '/start', 'menu', 'main menu'):
            from apps.ai.agent import get_agent
            get_agent().clear_history(phone, org=org)
            from apps.ai.confirmation import withdraw
            withdraw(phone, org)
            if platform:
                from apps.ai.platform_concierge import greeting
                cls._send_and_log(phone, greeting(text), session_db, org=org)
            else:
                cls._send_and_log(phone, cls._greeting(org, user), session_db, org=org)
            return

        # ── LISTING_PHOTOS: intercept text (done/skip) ────────────────────
        from .sessions import SessionManager as _SM
        _sess = {} if platform else _SM.get(phone)
        if _sess.get('state') == 'LISTING_PHOTOS':
            cls._close_confirmation(phone, org)
            _done_words = {'done', 'skip', 'finish', 'khatam', 'bas', 'ok',
                           'okay', 'no', 'cancel', 'quit', 'end', 'stop'}
            if text_lower in _done_words or text_lower.startswith('done'):
                _photo_count = _sess.get('context', {}).get('photo_count', 0)
                _SM.update(phone, state='IDLE', context={})
                if _photo_count:
                    _msg = (
                        f"Done! {_photo_count} photo{'s' if _photo_count > 1 else ''} added "
                        f"to your draft.\n\nSay *submit my listing* to send it for review. "
                        "Type *menu* for more options."
                    )
                else:
                    _msg = (
                        "Draft saved with no photos. Say *submit my listing* to send it for review.\n\n"
                        "You can always add photos later from the web portal. "
                        "Type *menu* for more options."
                    )
                cls._send_and_log(phone, _msg, session_db, org=org)
                return
            else:
                _remaining = cls._MAX_WA_PHOTOS - _sess.get('context', {}).get('photo_count', 0)
                cls._send_and_log(
                    phone,
                    f"Send a photo to add it to your listing ({_remaining} slot{'s' if _remaining > 1 else ''} left), "
                    "or type *done* to finish.",
                    session_db,
                    org=org,
                )
                return

        # ── Route through AI Service Manager ──────────────────────────────────
        # Note: gateway-level rate limiting (15/min) is handled in WhatsAppWebhookView
        # before messages are queued. No second rate-limit layer needed here.
        # Adds guardrails, intent pre-classification, dynamic context injection,
        # and direct tool routing for deterministic intents (scam check, tax calc).
        try:
            from apps.ai.service import get_service_manager
            svc   = get_service_manager()
            logger.debug("[MSG] phone=%s len=%d", phone, len(text))                            # QA-BE-028: no message text
            reply = svc.process(phone, text, user, organization=org, platform=platform)
        except Exception:
            logger.exception(f"ServiceManager crashed for phone={phone}")
            reply = (
                "Something went wrong on my end. Please try again in a moment.\n"
                "Type *menu* to restart."
            )

        cls._send_and_log(phone, reply, session_db, org=org)

    @staticmethod
    def _names_listing(caption: str) -> bool:
        from apps.ai.platform_concierge import listing_in
        try:
            return listing_in(caption) is not None
        except Exception:
            return False

    @staticmethod
    def _platform_document_reply() -> str:
        from apps.ai.platform_concierge import document_reply
        return document_reply()

    @classmethod
    def _wait_for_team(cls, message_data: dict, phone: str, session_db, org, msg_type: str):
        """Keep the message and flag the conversation for a person; nothing is answered or read by the AI."""
        cls._close_confirmation(phone, org)
        media = message_data.get(msg_type) if isinstance(message_data.get(msg_type), dict) else {}
        body = (message_data.get('text', {}).get('body', '') or media.get('caption', '')
                or f'[{"location pin" if msg_type == "location" else msg_type}]')
        from . import control
        control.request_handoff(session_db, 'ai_off')      # first: the live event then says needs_reply
        if org is not None:
            cls._broadcast_to_agent_room(message_data, session_db, org, msg_type)
        cls._log_inbound(message_data, session_db, body, msg_type)

    @staticmethod
    def _close_confirmation(phone: str, org=None):
        """This message is not handled by the AI service, so it did not answer its proposal."""
        from apps.ai.confirmation import close_reply_window
        close_reply_window(phone, org)

    # ─── Listing photo upload ────────────────────────────────────────────────

    _MAX_WA_PHOTOS = 5

    @classmethod
    def _handle_listing_photo(cls, phone: str, image_bytes: bytes, mime: str, user, session: dict) -> str:
        from .sessions import SessionManager
        ctx         = session.get('context', {})
        prop_id     = ctx.get('property_id')
        photo_count = ctx.get('photo_count', 0)

        if not prop_id:
            SessionManager.update(phone, state='IDLE', context={})
            return (
                "Something went wrong finding your listing. "
                "Your property is saved — add photos any time from the web portal."
            )

        try:
            from django.conf import settings
            from django.core.files.base import ContentFile
            from apps.core.images import ImageRejected, sanitize_image
            from apps.properties.models import Property, PropertyImage

            prop = Property.objects.get(id=prop_id, owner=user)
            # T-1110 / KI-058: the same sniff + re-encode as the web upload (EXIF/GPS stripped,
            # stored as <uuid>.<detected ext>, thumbnail, hashes for duplicate detection).
            try:
                clean = sanitize_image(ContentFile(image_bytes), thumbnail_side=settings.IMAGE_THUMB_SIDE)
            except ImageRejected as exc:
                return f"Couldn't use that photo: {exc} Send a JPEG or PNG photo, or type *done* to finish."
            if prop.images.filter(sha256=clean.sha256).exists():
                return "This photo is already on your listing. Send a different one or type *done* to finish."
            PropertyImage.objects.create(
                property=prop, image=clean.content, thumbnail=clean.thumbnail, order=photo_count,
                width=clean.width, height=clean.height, size_bytes=clean.size, sha256=clean.sha256,
                dhash=clean.dhash, uploaded_by=user)

            photo_count += 1
            remaining = cls._MAX_WA_PHOTOS - photo_count

            if photo_count >= cls._MAX_WA_PHOTOS:
                SessionManager.update(phone, state='IDLE', context={})
                return (
                    f"Photo {photo_count}/{cls._MAX_WA_PHOTOS} added. "
                    f"Maximum reached — your draft has {photo_count} photos. "
                    "Say *submit my listing* to send it for review.\n\nType *menu* for more options."
                )

            SessionManager.update(phone, state='LISTING_PHOTOS', context={
                'property_id': prop_id,
                'photo_count': photo_count,
            })
            return (
                f"Photo {photo_count}/{cls._MAX_WA_PHOTOS} added.\n\n"
                f"Send another photo or type *done* to finish. "
                f"({remaining} slot{'s' if remaining > 1 else ''} remaining)"
            )

        except Property.DoesNotExist:
            SessionManager.update(phone, state='IDLE', context={})
            return "Couldn't find your listing. Type *menu* to start over."
        except Exception as exc:
            logger.error(f"WA photo upload failed phone={phone}: {exc}")
            return "Couldn't save that photo. Please try again or type *done* to finish."

    # ─── Image handling ───────────────────────────────────────────────────────

    _DOC_CAPTION_KEYWORDS = {
        'verify', 'check', 'fard', 'allotment', 'deed', 'registry',
        'noc', 'document', 'doc', 'certificate', 'cnic', 'poa',
        'scan', 'ocr', 'read', 'tassdeq', 'tasdeeq',
    }

    @classmethod
    def _is_document_request(cls, caption: str) -> bool:
        cap = caption.lower()
        return any(kw in cap for kw in cls._DOC_CAPTION_KEYWORDS)

    @staticmethod
    def _refusal_text(reason: str) -> str:
        return (f"I can't accept that file. {reason}\n"
                "Please send a clear photo (JPEG or PNG) or a plain PDF of the document.")

    @classmethod
    def _document_refusal(cls, data: bytes, mime: str) -> str | None:
        """The reply refusing a document that fails KI-058's checks, or None if it passes."""
        from apps.core.documents import DocumentRejected, sanitize_document
        try:
            sanitize_document(data, mime)
        except DocumentRejected as exc:
            logger.info("WA document refused (%s): %s", mime, exc)
            return cls._refusal_text(str(exc))
        return None

    @classmethod
    def _handle_image(cls, phone: str, image_bytes: bytes, mime: str,
                      caption: str, user, org=None) -> str:
        # KI-058 / T-1110: sniff and re-encode before the bytes reach an LLM or a DocumentScan
        # (EXIF, GPS and appended payloads are dropped; a mislabelled file is refused).
        from apps.core.documents import DocumentRejected, sanitize_document
        try:
            clean = sanitize_document(image_bytes, mime)
        except DocumentRejected as exc:
            return cls._refusal_text(str(exc))
        if clean.is_pdf:
            return cls._refusal_text('Send the document as a photo to have it read.')
        image_bytes, mime = clean.data, clean.content_type
        try:
            from apps.ai.agent import get_agent
            from apps.config.services import SystemConfigService
            agent = get_agent()
            if cls._is_document_request(caption):
                if not SystemConfigService.get_features().get('feature_document_verification', True):
                    return (
                        "Document verification is not currently available.\n"
                        "Please contact support for assistance."
                    )
                return agent.verify_document_image(phone, image_bytes, mime, caption, user, organization=org)
            return agent.chat_with_image(phone, image_bytes, mime, caption, user, organization=org)
        except Exception as exc:
            logger.error(f"Image analysis failed: {exc}")
            return (
                "I received your image but couldn't analyze it right now.\n"
                "For property documents, send the photo with a caption like:\n"
                "*'verify fard'*, *'check allotment letter'*, or *'scan NOC'*"
            )

    # ─── Media download ───────────────────────────────────────────────────────

    @classmethod
    def _download_media(cls, media_id: str, mime_type: str, org=None) -> tuple:
        if not media_id:
            return None, mime_type
        try:
            data = get_wa_client(org).download_media(media_id)
            return data, mime_type
        except Exception as exc:
            logger.error(f"Media download failed id={media_id}: {exc}")
            return None, mime_type

    # ─── Voice transcription ──────────────────────────────────────────────────

    @classmethod
    def _transcribe_voice(cls, message_data: dict, phone: str, org=None) -> str:
        audio_info = message_data.get('audio', {})

        # Fast-path: dedicated transcribe_audio_task already ran STT — skip re-download.
        if (pre := audio_info.get('_transcript')) is not None:
            logger.debug("[AUDIO] phone=%s using pre-fetched transcript len=%d", phone, len(pre))
            return pre

        media_id  = audio_info.get('id')
        mime_type = audio_info.get('mime_type', 'audio/ogg')
        if not media_id:
            logger.warning(f"Audio message from {phone} has no media_id — skipping download")
            return ''
        try:
            logger.debug(f"[AUDIO] phone={phone} downloading media_id={media_id}")
            audio_bytes = get_wa_client(org).download_media(media_id)
            logger.debug(f"[AUDIO] downloaded {len(audio_bytes)} bytes, mime={mime_type}")
            from apps.ai import providers
            if providers.active(org) is not None:            # ADR-115: not through the platform's circuit
                from apps.whatsapp.stt_services import STTService
                return STTService.transcribe(audio_bytes, mime_type, organization=org).text
            from apps.ai.agent import get_agent
            from apps.resilience.resilience_engine import whisper_stt_circuit
            from apps.resilience.fallbacks import WhisperLocalFallback
            transcript = whisper_stt_circuit.call(
                get_agent().transcribe_audio,
                audio_bytes, mime_type,
                fallback_fn=WhisperLocalFallback.transcribe,
            )
            if transcript:
                logger.debug("[AUDIO] transcribed: %d characters", len(transcript))   # QA-BE-035
            else:
                logger.debug("[AUDIO] transcription returned empty (no Gemini key in local mode?)")
            logger.info("Voice transcribed phone=%s: %d characters", phone, len(transcript or ""))  # QA-BE-028: no text
            return transcript
        except Exception as exc:
            logger.error(f"Voice transcription failed phone={phone}: {exc}", exc_info=True)
            return ''

    # ─── Utilities ────────────────────────────────────────────────────────────

    @classmethod
    def _greeting(cls, org=None, user=None) -> str:
        from apps.config.services import SystemConfigService
        features = SystemConfigService.get_features()
        LINES = {
            'feature_property_search':       "• 🔍 *Property search* — text or voice",
            'feature_property_listing':      "• 📋 *List your property* for sale",
            'feature_tax_advice':            "• 💰 *Tax advice* — advance tax, CGT, rental tax",
            'feature_loan_eligibility':      "• 🏦 *Loan eligibility* — Apna Ghar & banks",
            'feature_scam_check':            "• 🛡️ *Scam/fraud check* — verify any deal",
            'feature_document_verification': "• 📄 *Document verification* — send a photo",
            'feature_talk_to_agent':         "• 🤝 *Talk to an agent* — connect with a verified agent",
            'feature_deal_lock':             "• 🔒 *Deal Lock* — reserve a property (token payment)",
            'feature_property_audit':        "• 📊 *Property Audit* — detailed risk & investment report",
        }
        lines = '\n'.join(v for k, v in LINES.items() if features.get(k, True))
        # FBG-042: market and language copy with the AI disclosure and the organization's name
        from apps.markets.greetings import greeting
        custom = ''
        if org is not None:
            cfg = getattr(org, 'whatsapp_config', None) if hasattr(org, 'whatsapp_config') else None
            custom = getattr(cfg, 'localized_greeting', '') or ''
        from apps.markets.services import org_country
        return greeting(org_country(org), getattr(org, 'name', None),
                        preferred=getattr(user, 'locale', '') or None, custom=custom,
                        features=f"I can help with:\n{lines}")

    @classmethod
    def _broadcast_to_agent_room(cls, message_data: dict, session_db, org, msg_type: str):
        """
        Broadcast a raw WhatsApp payload to the org's agent room group.
        Fire-and-forget — no agent connected means the client gets no reply (correct).
        """
        from .inbound_resilience import mark_side_effect
        mark_side_effect()  # T-1020: agents would see the message twice on retry
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        from django.utils import timezone as _tz

        channel_layer = get_channel_layer()
        if channel_layer is None:
            logger.warning("No channel layer configured — cannot broadcast to agent room.")
            return

        from apps.leads.privacy import session_phone

        group_name = f"org_{org.id}_agent_room"
        lead_id = cls._resolve_lead_id(session_db, org)
        # KI-083: a person who withdrew the consent is shown without their number.
        phone = session_phone(session_db.phone, org.id)
        if phone is None:
            message_data = {k: v for k, v in message_data.items() if k != 'from'}

        payload = {
            "type":       "agent_message",
            "event":      "inbound_message",
            "session_id": str(session_db.id),
            "phone":      phone,
            "message":    message_data,
            "msg_type":   msg_type,
            "timestamp":  _tz.now().isoformat(),
            "lead_id":    str(lead_id) if lead_id else None,
        }
        try:
            async_to_sync(channel_layer.group_send)(group_name, payload)
        except Exception:
            logger.warning(f"group_send to {group_name} failed", exc_info=True)

    @classmethod
    def _resolve_lead_id(cls, session_db, org):
        try:
            from apps.leads.models import Lead
            return (
                Lead.objects.filter(user=session_db.user, organization=org)
                .values_list('id', flat=True)
                .first()
            )
        except Exception:
            return None

    @classmethod
    def _log_inbound(cls, message_data: dict, session_db, body: str, msg_type: str):
        wa_message_id = message_data.get('id', '')

        # Extract the WhatsApp media object ID for non-text messages so it can be
        # used later for deferred/lazy download without re-parsing raw_payload.
        _media_map = {'audio': 'audio', 'image': 'image', 'document': 'document'}
        media_id  = ''
        media_url = ''
        if msg_type in _media_map:
            _media_obj = message_data.get(_media_map[msg_type], {})
            media_id   = _media_obj.get('id', '')
            media_url  = _media_obj.get('_cdn_url', '')  # populated by dedicated media workers

        # T-3100b (ADR-064): one row in the message log, with the session and the
        # organization's lead of the person (no separate WhatsApp log and CRM mirror).
        try:
            from .history import record
            row = record(session_db, direction='inbound', body=body, msg_type=msg_type,
                         wa_message_id=wa_message_id, media_id=media_id, media_url=media_url)
        except Exception:
            logger.exception('whatsapp.log_inbound_failed')
            return
        try:                                          # FBG-006: live inbox
            from apps.core import realtime
            needs = (session_db.conversation_mode == WhatsAppSession.ConversationMode.AGENT_MANAGED
                     or session_db.handoff_requested_at is not None)
            data = {'session_id': str(session_db.pk), 'message_id': str(row.pk),
                    'preview': (body or '')[:120], 'needs_reply': needs}
            if row.lead_id:
                realtime.lead_event(row.lead, 'message.inbound', data)
            else:
                realtime.emit(session_db.organization_id, 'message.inbound', {'lead_id': None, **data})
        except Exception:
            logger.warning('whatsapp.inbound_event_failed', exc_info=True)

    @staticmethod
    def _crm_lead(user, org_id):
        """The lead of this chat's own organization: a chat is never filed under another lister (T-2050)."""
        from .history import crm_lead
        return crm_lead(user, org_id)

    @classmethod
    def _send_and_log(cls, phone: str, body: str, session_db, org=None):
        try:
            client = get_wa_client(org)
            resp   = client.send_text(phone, body, skip_window_check=True)
        except Exception as exc:
            logger.error(f"Failed to send reply to {phone}: {exc}")
            return
        try:
            from .history import fallback_id, record
            real_id = (resp.get('messages') or [{}])[0].get('id', '')
            row = record(session_db, direction='outbound', body=body, wa_message_id=real_id or fallback_id('out'),
                         organization_id=org.pk if org else session_db.organization_id)
            if real_id:                               # FBG-018: ticks follow from status webhooks
                from apps.leads.models import ConversationMessage as _CM
                _CM.objects.filter(pk=row.pk).update(delivery_status='sent', status_at=timezone.now())
            if row.lead_id:
                from apps.core import realtime
                realtime.lead_event(row.lead, 'message.outbound', {'session_id': str(session_db.pk),
                                                                   'message_id': str(row.pk), 'by': 'ai',
                                                                   'status': 'sent' if real_id else 'queued'})
        except Exception:
            logger.exception('whatsapp.log_outbound_failed')
