import logging
import time
from datetime import timedelta

import requests

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.whatsapp.client import WA_API_URL

logger = logging.getLogger(__name__)


# ── Primary webhook dispatcher ─────────────────────────────────────────────────

INBOUND_MAX_RETRIES = 6


def _retry_inbound(task, exc, message: dict, phone_number_id: str, otel_context: str):
    """Retry on a transient DB error; dead-letter once retries are exhausted (T-1020)."""
    from apps.whatsapp.inbound_resilience import dead_letter, retry_countdown
    retries = task.request.retries or 0
    if retries >= task.max_retries:
        dead_letter(message, phone_number_id, otel_context, exc)
        return 'dead_letter'
    countdown = retry_countdown(retries)
    logger.warning(
        "WA inbound transient DB error msg_id=%s — retry %d/%d in %ds: %s",
        message.get('id'), retries + 1, task.max_retries, countdown, exc,
    )
    raise task.retry(exc=exc, countdown=countdown)


@shared_task(
    bind=True,
    ignore_result=True,
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=INBOUND_MAX_RETRIES,
)
def process_incoming_whatsapp_task(self, message: dict, phone_number_id: str = '', otel_context: str = '',
                                   received_at: float | None = None, waited: int = 0):
    """
    Process one inbound WhatsApp message and record the webhook SLO metrics (ADR-050):
    receipt → pickup delay (first attempt only; ``received_at`` is the webhook's wall
    clock) and the outcome (``ok``, ``error``, ``retry``, ``dead_letter``).
    """
    from celery.exceptions import Retry
    from apps.core.metrics import webhook_processed_total, webhook_queue_delay_seconds

    if received_at and not (self.request.retries or 0) and not waited:
        try:
            webhook_queue_delay_seconds.labels(gateway='whatsapp').observe(
                max(time.time() - float(received_at), 0.0))
        except (TypeError, ValueError):
            pass
    try:
        from apps.ai.worker_room import turn
        text_turn = message.get('type', 'text') not in ('audio', 'image', 'document')     # media: their own tasks
        with turn(self, message.get('from', '') if text_turn else '', phone_number_id, waited) as go:
            if not go:
                return None
            outcome = _process_incoming(self, message, phone_number_id, otel_context)
    except Retry:
        webhook_processed_total.labels(gateway='whatsapp', result='retry').inc()
        raise
    except Exception:
        webhook_processed_total.labels(gateway='whatsapp', result='error').inc()
        raise
    webhook_processed_total.labels(gateway='whatsapp', result=outcome or 'ok').inc()
    return None


def _process_incoming(self, message: dict, phone_number_id: str = '', otel_context: str = ''):
    """
    Async Celery worker for a single inbound WhatsApp message.

    The webhook view returns 200 OK immediately after dispatching this task.
    Media messages (audio / image / document) are handed off to dedicated
    workers with separate resource profiles; text goes straight to the router.

    Re-deliveries (KI-019): the first user-visible response marks the message
    answered; a re-delivery after a worker crash then returns ``duplicate``.

    Retries (T-1020 / KI-019): transient DB errors (connection starvation) are
    retried with exponential backoff while the message sits in the Redis broker,
    but only if nothing user-visible was sent during the failed attempt. After
    the last retry the message goes to the Redis dead-letter list
    (``manage.py replay_whatsapp_dead_letters``). The webhook idempotency key
    only guards the view against Meta re-deliveries; it does not block these
    retries.
    """
    from apps.observability.celery_tracing import CeleryTaskTracer
    from apps.whatsapp.inbound_resilience import (
        TRANSIENT_DB_ERRORS, already_answered, remember_answered, track_side_effects,
    )
    from opentelemetry import context as otel_ctx_module

    msg_id   = message.get('id', '')
    phone    = message.get('from', '')
    msg_type = message.get('type', 'text')

    if not msg_id or not phone:
        logger.warning(                       # QA-BE-035: the shape, never the client's text
            "process_incoming_whatsapp_task: missing id or from — type=%s keys=%s",
            msg_type, sorted(message) if isinstance(message, dict) else type(message).__name__,
        )
        return

    # KI-019: a worker that died after replying leaves the message unacked; the
    # broker re-delivers it. Answering again would duplicate the reply.
    if already_answered(msg_id):
        logger.warning(
            "WA inbound msg_id=%s already answered by an earlier delivery — skipped", msg_id,
        )
        return 'duplicate'

    # Resolve org early so all downstream calls use org-specific credentials.
    from apps.whatsapp.client import get_wa_client
    from apps.whatsapp.numbers import org_for_number
    try:
        org = org_for_number(phone_number_id)
    except TRANSIENT_DB_ERRORS as exc:
        # Falling back to org=None here would answer with the wrong tenant's credentials.
        return _retry_inbound(self, exc, message, phone_number_id, otel_context)
    except Exception:
        org = None

    org_id = str(org.id) if org else None
    _otel_span, _otel_token = CeleryTaskTracer.instrument_task(
        self.request.id or '',
        'process_whatsapp',
        org_id,
        otel_context or None,
    )

    # Show blue ticks immediately (non-critical).
    try:
        get_wa_client(org).mark_read(msg_id)
    except Exception:
        pass

    # ── Dispatch to dedicated media workers ───────────────────────────────────
    if msg_type == 'audio':
        audio    = message.get('audio', {})
        media_id = audio.get('id', '')
        mime     = audio.get('mime_type', 'audio/ogg')
        if media_id:
            logger.info(
                "WA inbound audio phone=%s msg_id=%s media_id=%s — dispatching STT worker",
                phone, msg_id, media_id,
            )
            return _to_media_worker(
                transcribe_audio_task, (media_id, mime, phone, phone_number_id, message),
                message, phone_number_id, otel_context)

    elif msg_type == 'image':
        image    = message.get('image', {})
        media_id = image.get('id', '')
        mime     = image.get('mime_type', 'image/jpeg')
        if media_id:
            logger.info(
                "WA inbound image phone=%s msg_id=%s media_id=%s — dispatching Vision worker",
                phone, msg_id, media_id,
            )
            return _to_media_worker(
                process_image_task, (media_id, mime, phone, phone_number_id, image.get('caption', ''), message),
                message, phone_number_id, otel_context)

    elif msg_type == 'document':
        doc      = message.get('document', {})
        media_id = doc.get('id', '')
        mime     = doc.get('mime_type', 'application/pdf')
        if media_id:
            logger.info(
                "WA inbound document phone=%s msg_id=%s media_id=%s — dispatching OCR worker",
                phone, msg_id, media_id,
            )
            return _to_media_worker(
                process_document_task, (media_id, mime, phone, phone_number_id, doc.get('filename', ''), doc.get('caption', ''), message),
                message, phone_number_id, otel_context)

    # ── WhatsApp AI token guard ────────────────────────────────────────────────
    try:
        from apps.billing.ledger import UsageLedger
        from apps.whatsapp import automation
        if org is not None and automation.ai_replies_to(phone, org):     # else the router keeps it for the team
            plan = getattr(org, 'plan', 'trial')
            if not UsageLedger.within_limit(str(org.id), plan, 'wa_tokens'):
                logger.warning(
                    'WA token limit exhausted org=%s plan=%s — sending canned reply',
                    org.id, plan,
                )
                remember_answered(msg_id)
                get_wa_client(org).send_text(
                    phone,
                    'Our AI assistant is at capacity. One of our agents will follow up with you shortly.',
                    skip_window_check=True,
                )
                return
    except Exception:
        logger.exception('WA token guard failed phone=%s — proceeding', phone)

    # ── Text (and media fallbacks) → direct routing ───────────────────────────
    retry_exc = None
    crashed = False
    try:
        from apps.whatsapp.router import MessageRouter
        with track_side_effects(msg_id) as effects:
            try:
                MessageRouter.route(message, phone, phone_number_id)
            except TRANSIENT_DB_ERRORS as exc:
                if effects.count == 0:
                    retry_exc = exc
                else:
                    logger.exception(
                        "MessageRouter DB error after %d outbound side effect(s) — not retried "
                        "(would duplicate replies) phone=%s msg_id=%s",
                        effects.count, phone, msg_id,
                    )
    except Exception:
        logger.exception(
            "MessageRouter crashed for phone=%s msg_id=%s type=%s",
            phone, msg_id, msg_type,
        )
        crashed = True
    finally:
        try:
            _otel_span.end()
            if _otel_token is not None:
                otel_ctx_module.detach(_otel_token)
        except Exception:
            pass

    if retry_exc is not None:
        return _retry_inbound(self, retry_exc, message, phone_number_id, otel_context)
    return 'error' if crashed else 'ok'


# ── Dedicated media workers ────────────────────────────────────────────────────
#
# QA-BE-063: a voice note, photo or document is the client's message. It is kept in the queue until its worker is
# done (a killed worker's message is delivered again, and answered once), and it reaches the conversation even when
# WhatsApp does not hand over the file.

def _to_media_worker(task, args: tuple, message: dict, phone_number_id: str, otel_context: str):
    """Queue the message for its media worker, then mark it: a re-delivery is not queued twice."""
    from apps.whatsapp.inbound_resilience import dead_letter, remember_answered
    try:
        task.delay(*args)
    except Exception as exc:  # noqa: BLE001 - broker trouble: park it rather than lose it
        if not dead_letter(message, phone_number_id, otel_context, exc):
            raise
        return 'dead_letter'
    remember_answered(message.get('id', ''))
    return 'ok'


def _media_key(message: dict) -> str:
    """The marker of the media worker's own answer (the plain id means: handed to that worker)."""
    return f"{message['id']}:media" if message.get('id') else ''


def _media_done(message: dict) -> bool:
    from apps.whatsapp.inbound_resilience import already_answered
    if not already_answered(_media_key(message)):
        return False
    logger.warning('WA media msg_id=%s already answered by an earlier delivery — skipped', message.get('id'))
    return True


def _download_media(self, media_id: str, mime_type: str, phone_number_id: str):
    """The file, or None when WhatsApp does not give it (after the retries, for trouble that may pass)."""
    from apps.whatsapp.inbound_resilience import TRANSIENT_DB_ERRORS
    from apps.whatsapp.media_services import (
        MediaError, MediaRateLimitError, MediaUnavailableError, WhatsAppMediaDownloader,
    )
    from apps.whatsapp.numbers import org_for_number
    try:
        return WhatsAppMediaDownloader.download(media_id, mime_type, organization=org_for_number(phone_number_id))
    except (MediaRateLimitError, MediaUnavailableError, *TRANSIENT_DB_ERRORS) as exc:
        if self.request.retries < self.max_retries:
            logger.warning('Media download media_id=%s: %s — retry %d/%d', media_id, type(exc).__name__,
                           self.request.retries + 1, self.max_retries)
            raise self.retry(exc=exc)
        logger.error('Media download given up media_id=%s: %s', media_id, exc)
    except MediaError as exc:
        logger.error('Media download failed media_id=%s: %s', media_id, exc)
    return None


def _route_media(self, message: dict, phone: str, phone_number_id: str) -> None:
    """Route; when the database was away and nothing was sent yet, try again, and park the message at the end."""
    failed = _safe_route(message, phone, phone_number_id)
    if not isinstance(failed, Exception):
        return
    if self.request.retries < self.max_retries:
        raise self.retry(exc=failed)
    from apps.whatsapp.inbound_resilience import dead_letter, forget_answered
    forget_answered(message.get('id', ''))
    dead_letter(message, phone_number_id, '', failed)


@shared_task(bind=True, max_retries=3, default_retry_delay=30, ignore_result=True, acks_late=True,
             reject_on_worker_lost=True)
def transcribe_audio_task(
    self,
    media_id: str,
    mime_type: str,
    phone: str,
    phone_number_id: str,
    message_data: dict,
    waited: int = 0,
):
    """
    STT pipeline for inbound voice notes.

    1. Download binary via WhatsAppMediaDownloader (with S3 archival)
    2. Transcribe via STTService (OpenAI Whisper → Gemini fallback)
    3. Inject transcript into message_data so MessageRouter skips re-download
    4. Route through MessageRouter → AI → reply
    """
    from apps.ai.worker_room import turn
    with turn(self, phone, phone_number_id, waited) as go:
        if go:
            _transcribe_audio(self, media_id, mime_type, phone, phone_number_id, message_data)


def _transcribe_audio(self, media_id, mime_type, phone, phone_number_id, message_data):
    from apps.whatsapp.stt_services import STTService

    if _media_done(message_data):
        return

    # ── 1. Download ───────────────────────────────────────────────────────────
    result = _download_media(self, media_id, mime_type, phone_number_id)
    if result is None:
        # Route anyway so the user gets a graceful error reply.
        message_data.setdefault('audio', {})['_transcript'] = ''
        _route_media(self, message_data, phone, phone_number_id)
        return

    # ── 2. Transcribe ─────────────────────────────────────────────────────────
    from apps.whatsapp import automation
    from apps.whatsapp.router import MessageRouter
    if not automation.ai_replies_to(phone, MessageRouter._resolve_org(phone_number_id)):
        if result.cdn_url:                        # FBG-066/083: kept for the team, not read by the AI
            message_data.setdefault('audio', {})['_cdn_url'] = result.cdn_url
        _route_media(self, message_data, phone, phone_number_id)
        return
    transcript = STTService.transcribe(result.data, result.mime_type,
                                       organization=MessageRouter._resolve_org(phone_number_id))
    logger.info(
        "Audio transcribed phone=%s provider=%s lang=%s len=%d",
        phone, transcript.provider, transcript.language, len(transcript.text),
    )

    # ── 3. Inject pre-fetched data into message_data ──────────────────────────
    # MessageRouter._transcribe_voice checks for '_transcript' first, skipping re-download.
    audio_meta = message_data.setdefault('audio', {})
    audio_meta['_transcript'] = transcript.text
    if result.cdn_url:
        audio_meta['_cdn_url'] = result.cdn_url

    # ── 4. Route ──────────────────────────────────────────────────────────────
    _route_media(self, message_data, phone, phone_number_id)


@shared_task(bind=True, max_retries=3, default_retry_delay=30, ignore_result=True, acks_late=True,
             reject_on_worker_lost=True)
def process_image_task(
    self,
    media_id: str,
    mime_type: str,
    phone: str,
    phone_number_id: str,
    caption: str,
    message_data: dict,
    waited: int = 0,
):
    """
    Vision/OCR pipeline for inbound images.

    Downloads the image (archiving to S3 when configured), then routes through
    MessageRouter which handles vision analysis via the existing agent.
    """
    from apps.ai.worker_room import turn
    with turn(self, phone, phone_number_id, waited) as go:
        if go:
            _process_image(self, media_id, mime_type, phone, phone_number_id, caption, message_data)


def _process_image(self, media_id, mime_type, phone, phone_number_id, caption, message_data):
    if _media_done(message_data):
        return
    result = _download_media(self, media_id, mime_type, phone_number_id)
    if result is not None and result.cdn_url:
        message_data.setdefault('image', {})['_cdn_url'] = result.cdn_url
    _route_media(self, message_data, phone, phone_number_id)


@shared_task(bind=True, max_retries=3, default_retry_delay=30, ignore_result=True, acks_late=True,
             reject_on_worker_lost=True)
def process_document_task(
    self,
    media_id: str,
    mime_type: str,
    phone: str,
    phone_number_id: str,
    filename: str,
    caption: str,
    message_data: dict,
    waited: int = 0,
):
    """
    OCR pipeline for inbound documents (PDF / image-as-document).

    Archives to S3 when configured, then routes through MessageRouter for
    vision-LLM extraction and DocumentScan persistence.
    """
    from apps.ai.worker_room import turn
    with turn(self, phone, phone_number_id, waited) as go:
        if go:
            _process_document(self, media_id, mime_type, phone, phone_number_id, filename, caption, message_data)


def _process_document(self, media_id, mime_type, phone, phone_number_id, filename, caption, message_data):
    if _media_done(message_data):
        return
    result = _download_media(self, media_id, mime_type, phone_number_id)
    if result is not None and result.cdn_url:
        message_data.setdefault('document', {})['_cdn_url'] = result.cdn_url
    _route_media(self, message_data, phone, phone_number_id)


def _safe_route(message_data: dict, phone: str, phone_number_id: str) -> Exception | None:
    """
    Call MessageRouter.route, logging any crash without re-raising. The first thing sent marks the message
    answered. Returns the error when the database was away and nothing had been sent: routing again is safe.
    """
    from apps.whatsapp.inbound_resilience import TRANSIENT_DB_ERRORS, track_side_effects
    try:
        from apps.whatsapp.router import MessageRouter
        with track_side_effects(_media_key(message_data)) as effects:
            try:
                MessageRouter.route(message_data, phone, phone_number_id)
            except TRANSIENT_DB_ERRORS as exc:
                if effects.count == 0:
                    return exc
                raise
    except Exception:
        logger.exception(
            "MessageRouter crashed in media worker phone=%s type=%s",
            phone, message_data.get('type', '?'),
        )
    return None


# ── Scheduled health checks ────────────────────────────────────────────────────

@shared_task
def check_whatsapp_token_health():
    """
    Runs every 6 hours. Verifies the global token (SystemConfig) and every active
    organization's own token by calling the phone-number endpoint. Each result is
    counted (``realtron_whatsapp_token_checks_total``, alert ``WhatsAppTokenInvalid``)
    and an invalid token is reported to admins **by email and in the inbox**: the
    WhatsApp channel itself is what has stopped working (runbook:
    docs/runbooks/whatsapp-token-expiry.md).
    Returns the global result.
    """
    from apps.config.services import SystemConfigService
    from apps.core.metrics import whatsapp_token_checks_total

    from .models import OrgWhatsAppConfig

    token    = SystemConfigService.get('wa_access_token')
    phone_id = SystemConfigService.get('wa_phone_number_id')
    if not token or not phone_id:
        logger.warning(
            "check_whatsapp_token_health: wa_access_token or wa_phone_number_id not "
            "configured in SystemConfig — skipping the global check."
        )
        result = 'unconfigured'
    else:
        result = _check_token(token, phone_id)
    whatsapp_token_checks_total.labels(scope='global', result=result).inc()
    if result == 'invalid_token':
        logger.critical("WhatsApp token is INVALID or EXPIRED. Update wa_access_token in SystemConfig immediately.")
        _alert_admins(
            title='WhatsApp Token Expired',
            message=('The WhatsApp access token is invalid or expired, so WhatsApp messaging is offline. '
                     'Update wa_access_token in System Setup > WhatsApp API. '
                     'Runbook: docs/runbooks/whatsapp-token-expiry.md'),
        )

    bad = []
    for cfg in OrgWhatsAppConfig.objects.filter(is_active=True).exclude(phone_number_id='').select_related('organization'):
        if not cfg.access_token:
            continue
        org_result = _check_token(cfg.access_token, cfg.phone_number_id)
        whatsapp_token_checks_total.labels(scope='org', result=org_result).inc()
        if org_result == 'invalid_token':
            logger.critical('WhatsApp token invalid for organization=%s', cfg.organization_id)
            bad.append(cfg.organization.name)
    if bad:
        _alert_admins(
            title='WhatsApp Token Expired (organizations)',
            message=(f'The WhatsApp token of {len(bad)} organization(s) is invalid or expired: '
                     f'{", ".join(sorted(bad)[:20])}. Their WhatsApp numbers cannot send. '
                     'Runbook: docs/runbooks/whatsapp-token-expiry.md'),
            path='/admin/organizations',
        )
    return result


def _check_token(token: str, phone_id: str) -> str:
    """ok | invalid_token | error. The token is never logged."""
    try:
        r = requests.get(f"{WA_API_URL}/{phone_id}", headers={'Authorization': f'Bearer {token}'}, timeout=10)
    except requests.exceptions.RequestException as exc:
        logger.error("check_whatsapp_token_health: request failed: %s", type(exc).__name__)
        return 'error'
    if r.status_code in (401, 403):
        return 'invalid_token'
    if r.status_code >= 400:
        logger.error("check_whatsapp_token_health: HTTP %s", r.status_code)
        return 'error'
    return 'ok'


@shared_task
def revert_orphaned_agent_sessions() -> int:
    """
    Flip AGENT_MANAGED sessions back to AI_MANAGED when their Redis lock has
    expired. Runs every 60 seconds via Celery Beat.
    Returns the number of sessions reverted.
    """
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    from django.core.cache import cache
    from .models import WhatsAppSession

    channel_layer = get_channel_layer()

    from django.db import transaction
    from .control import revert

    # select_for_update needs a transaction: without one the query raises
    # TransactionManagementError on every beat tick (TestCase hid this).
    reverted_sessions = []
    with transaction.atomic():
        orphaned = list(
            WhatsAppSession.objects.filter(
                conversation_mode=WhatsAppSession.ConversationMode.AGENT_MANAGED
            ).select_for_update(skip_locked=True)
        )
        for session in orphaned:
            lock_key = f"wa:agent_lock:{session.id}"
            if cache.get(lock_key) is not None:
                continue
            revert(session)                            # clears controlled_by, emits control.changed
            reverted_sessions.append(session)

    for session in reverted_sessions:
        if channel_layer and session.organization_id:
            group = f"org_{session.organization_id}_agent_room"
            try:
                async_to_sync(channel_layer.group_send)(group, {
                    "type":       "agent_message",
                    "event":      "session_reverted",
                    "session_id": str(session.id),
                })
            except Exception:
                pass

    reverted = len(reverted_sessions)
    return reverted


def _alert_admins(title: str, message: str, path: str = '/admin/system/config'):
    """FBG-131: super and ops admins, opening the WhatsApp settings of the platform config."""
    from apps.notifications.services import notify_platform_admins
    notify_platform_admins(('ops_admin',), title=title, message=message, event='ops.alert', path=path,
                           send_email=True)


# ── Meta Graph API profile sync ─────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    ignore_result=True,
)
def push_wa_business_profile_to_meta(self, org_id: str):
    """
    Push OrgWhatsAppConfig directory fields to Meta's Business Profile API.
    Retries up to 3 times with exponential backoff (60s, 300s, 900s).
    """
    from apps.whatsapp.models import OrgWhatsAppConfig
    from django.utils import timezone as _tz

    try:
        cfg = OrgWhatsAppConfig.objects.get(organization_id=org_id)
    except OrgWhatsAppConfig.DoesNotExist:
        logger.warning("push_wa_business_profile_to_meta: no config for org %s", org_id)
        return

    if not cfg.access_token or not cfg.phone_number_id:
        logger.warning(
            "push_wa_business_profile_to_meta: org %s missing token or phone_number_id",
            org_id,
        )
        return

    url     = f"{WA_API_URL}/{cfg.phone_number_id}/whatsapp_business_profile"
    headers = {
        'Authorization': f'Bearer {cfg.access_token}',
        'Content-Type':  'application/json',
    }
    vertical = cfg.category_tags[0] if cfg.category_tags else ''
    payload  = {
        'messaging_product': 'whatsapp',
        'description':       cfg.localized_greeting[:256] if cfg.localized_greeting else '',
        'vertical':          vertical,
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        resp.raise_for_status()
        cfg.meta_profile_synced_at = _tz.now()
        cfg.save(update_fields=['meta_profile_synced_at'])
        logger.info("push_wa_business_profile_to_meta: success org=%s", org_id)
    except requests.HTTPError as exc:
        countdown = 60 * (5 ** self.request.retries)
        logger.warning(
            "push_wa_business_profile_to_meta: HTTP %s for org %s — retry %d/%d in %ds",
            exc.response.status_code, org_id, self.request.retries, self.max_retries, countdown,
        )
        raise self.retry(exc=exc, countdown=countdown)
    except Exception as exc:
        logger.error("push_wa_business_profile_to_meta: unexpected error org=%s: %s", org_id, exc)
        raise self.retry(exc=exc, countdown=60 * (5 ** self.request.retries))


@shared_task(bind=True, max_retries=3, default_retry_delay=60, queue='high-resource')
def provision_organization_live(self, org_id: str):
    from apps.whatsapp.production_provisioner import ProductionProvisioningService
    try:
        service = ProductionProvisioningService()
        service.run(org_id)
    except Exception as exc:
        logger.error("provision_organization_live: unexpected error org=%s: %s", org_id, exc)
        if self.request.retries >= self.max_retries:
            _provisioning_gave_up(org_id)
        raise self.retry(exc=exc)


# QA-BE-057: going live was one queued task. Lost on the way (broker down or restarted, a worker killed), the
# organization stayed in the sandbox, or at "provisioning", for ever; after a payment nothing started it again.
# The record is now the request: written with the plan, and queued again until the run ends in production or failed.
PROVISIONING_REDRIVE_AFTER = timedelta(minutes=15)
PROVISIONING_REDRIVE_WINDOW = timedelta(days=3)


def request_provisioning(org) -> None:
    """Record that ``org`` should go live, in the caller's transaction, and queue it after commit."""
    from apps.organizations.models import OrgProvisioningRecord
    OrgProvisioningRecord.get_or_create_for_org(org).save(update_fields=['updated_at'])
    org_id = str(org.pk)
    transaction.on_commit(lambda: provision_organization_live.delay(org_id), robust=True)


def _provisioning_gave_up(org_id: str) -> None:
    """Out of retries: say so, so an admin sees "failed" with Retry instead of "provisioning"."""
    from apps.organizations.models import Organization, OrgProvisioningRecord
    from apps.whatsapp.production_provisioner import ProductionProvisioningService
    try:
        record = OrgProvisioningRecord.objects.select_related('organization').filter(organization_id=org_id).first()
        if record is not None and record.operational_mode != Organization.OperationalMode.PRODUCTION:
            ProductionProvisioningService()._fail(record.organization, record, record.last_step,
                                                  'Setup stopped unexpectedly. Try again.')
    except Exception:  # noqa: BLE001 - the sweep tries again
        logger.exception('provision_organization_live: could not record the failure org=%s', org_id)


@shared_task(ignore_result=True)
def redrive_stalled_provisioning(now=None) -> int:
    from apps.organizations.models import Organization, OrgProvisioningRecord
    now = now or timezone.now()
    Mode = Organization.OperationalMode
    ids = list(OrgProvisioningRecord.objects.filter(
        operational_mode__in=(Mode.SANDBOX, Mode.PROVISIONING), organization__is_active=True,
        updated_at__lt=now - PROVISIONING_REDRIVE_AFTER, updated_at__gte=now - PROVISIONING_REDRIVE_WINDOW,
    ).values_list('organization_id', flat=True))
    for pk in ids:
        provision_organization_live.delay(str(pk))
    if ids:
        logger.warning('redrive_stalled_provisioning: re-queued %d organization(s)', len(ids))
    return len(ids)


@shared_task(bind=True, max_retries=2, queue='default', name='whatsapp.process_copilot_recommendations')
def process_copilot_recommendations(self, session_id: str):
    """
    Build AI co-pilot recommendations for the latest inbound message in a session.
    Broadcasts results to the copilot_{org_id}_{session_id} channel group.
    Must complete in < 120ms in tests (LLM is mocked).
    """
    import time
    t0 = time.perf_counter()
    try:
        from apps.whatsapp.models import WhatsAppSession, CopilotRecommendation
        from apps.whatsapp.history import session_log          # T-3100b: both logs, agent sends included
        from apps.whatsapp.copilot_stream import CopilotIntentExtractor, CopilotRecommendationEngine

        session = WhatsAppSession.objects.select_related('organization').get(id=session_id)

        if not session.copilot_active or session.conversation_mode != 'AGENT_MANAGED' or not session.controlled_by_id:
            return                                              # FBG-154: only for a chat someone holds
        from apps.compliance import consent
        if not consent.allows(session.user, consent.AI):       # FBG-083
            return

        # Get latest inbound message text
        latest = (
            session_log(session)
            .filter(direction='inbound')
            .order_by('-created_at')
            .values('body', 'msg_type')
            .first()
        )
        if not latest:
            return

        message_text = latest.get('body') or f"[{latest.get('msg_type', 'unknown')}]"
        msg_index = session_log(session).count()

        # Extract intent
        intent = CopilotIntentExtractor.extract(message_text)

        # Build recommendations
        org = session.organization
        items = CopilotRecommendationEngine.build_recommendations(intent, session, org, message_text)

        # Persist
        recs = [
            CopilotRecommendation(
                session=session,
                recommendation_type=item.type,
                content=item.payload,
                source_message_index=msg_index,
            )
            for item in items
        ]
        if recs:
            CopilotRecommendation.objects.bulk_create(recs)

        # Broadcast to copilot group
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync
        channel_layer = get_channel_layer()
        if channel_layer:
            group_name = f'copilot_{org.id}_{session_id}'
            serialized = [
                {'type': r.recommendation_type, 'payload': r.content, 'id': str(r.id)}
                for r in recs
            ]
            async_to_sync(channel_layer.group_send)(group_name, {
                'type': 'copilot_update',
                'recommendations': serialized,
            })

        elapsed = time.perf_counter() - t0
        if elapsed > 0.120:
            logger.warning('process_copilot_recommendations took %.0fms session=%s', elapsed * 1000, session_id)

    except Exception as exc:
        logger.error('process_copilot_recommendations failed session=%s: %s', session_id, exc, exc_info=True)
        raise self.retry(exc=exc, countdown=10)


@shared_task(name='whatsapp.prune_copilot_recommendations', queue='default')
def prune_copilot_recommendations():
    """Daily cleanup of copilot recommendations older than 24 hours."""
    from django.utils import timezone
    from datetime import timedelta
    from apps.whatsapp.models import CopilotRecommendation
    cutoff = timezone.now() - timedelta(hours=24)
    deleted, _ = CopilotRecommendation.objects.filter(created_at__lt=cutoff).delete()
    logger.info('prune_copilot_recommendations: deleted %d rows', deleted)


@shared_task(ignore_result=True)
def resend_buffered_replies():
    """KI-114 / T-5102: resend failed replies for up to an hour (apps.whatsapp.resend)."""
    from .resend import resend_buffered
    return resend_buffered()

