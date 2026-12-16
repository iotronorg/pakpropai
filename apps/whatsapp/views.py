import hashlib
import hmac
import json
import logging
import time
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from django.shortcuts import get_object_or_404
from apps.core.throttles import WhatsAppWebhookThrottle
from apps.core.private_files import IN_APP_TTL, signed_url
from apps.core.permissions import IsAgentOrAdmin, get_user_org
from apps.observability.decorators import trace_whatsapp_webhook, _trace_context
import requests as _http_requests
from . import openapi as API
from .models import OrgWhatsAppConfig, WhatsAppSession, WhatsAppMessage
from .serializers import OrgWhatsAppConfigSerializer

logger = logging.getLogger(__name__)


@API.webhook
class WhatsAppWebhookView(APIView):
    permission_classes     = [AllowAny]
    authentication_classes = []
    throttle_classes       = [WhatsAppWebhookThrottle]

    # --- GET: Meta verifies us once on setup --------------------------
    def get(self, request):
        mode      = request.GET.get('hub.mode')
        token     = request.GET.get('hub.verify_token', '')
        challenge = request.GET.get('hub.challenge', '')

        if mode != 'subscribe' or not token:
            return HttpResponse(status=403)

        # Try per-org verify_token first
        cfg = OrgWhatsAppConfig.find_by_verify_token(token, is_active=True)
        if cfg is not None:
            import hmac as _hmac
            from django.utils import timezone as _tz
            if _hmac.compare_digest(cfg.verify_token or '', token):
                cfg.webhook_verified_at = _tz.now()
                cfg.save(update_fields=['webhook_verified_at'])
                return HttpResponse(challenge, content_type='text/plain')

        # Fallback to global platform token
        import hmac as _hmac
        if settings.WA_VERIFY_TOKEN and _hmac.compare_digest(token, settings.WA_VERIFY_TOKEN):
            return HttpResponse(challenge, content_type='text/plain')

        return HttpResponse(status=403)

    # --- POST: Meta delivers messages here ----------------------------
    @trace_whatsapp_webhook
    def post(self, request):
        # Phase 1: Parse payload to extract phone_number_id (stateless — no DB writes).
        # Must happen before signature check so we can look up the org's secret.
        from apps.core.metrics import webhook_events_total
        try:
            payload = json.loads(request.body.decode())
        except (json.JSONDecodeError, UnicodeDecodeError):
            webhook_events_total.labels(gateway='whatsapp', result='bad_payload').inc()
            return Response(status=400)

        # QA-BE-004: this runs before the signature check, so anyone can send any JSON here. Meta's
        # payload is an object of entries → changes → value objects; any other shape is refused (400),
        # not left to raise (500, an error report per request).
        try:
            number_ids = list(dict.fromkeys(
                pnid for entry in payload.get('entry', []) for change in entry.get('changes', [])
                if (pnid := change.get('value', {}).get('metadata', {}).get('phone_number_id', ''))))
            if not all(isinstance(p, str) for p in number_ids):
                raise TypeError('phone_number_id')
        except (AttributeError, TypeError):
            webhook_events_total.labels(gateway='whatsapp', result='bad_payload').inc()
            return Response(status=400)
        phone_number_id = number_ids[0] if number_ids else ''

        # Phase 2: Resolve per-org app_secret; fall back to global. FBG-070: only the organization
        # Meta confirmed for the number is trusted, never whoever typed the id in; and its secret
        # vouches for its own number alone, so a payload that mixes numbers needs one secret for all.
        secrets = {self._secret_for(pnid) for pnid in number_ids} or {settings.WA_APP_SECRET}
        if len(secrets) > 1:
            logger.warning('WA webhook: one payload for numbers with different secrets')
            webhook_events_total.labels(gateway='whatsapp', result='invalid_sig').inc()
            return Response(status=403)
        app_secret = secrets.pop()

        # Phase 3: Verify HMAC-SHA256 signature using the resolved secret.
        signature = request.headers.get('X-Hub-Signature-256', '')
        if not self._is_signature_valid(request.body, signature, app_secret):
            logger.warning(
                "WA webhook: invalid signature for phone_number_id=%s", phone_number_id
            )
            webhook_events_total.labels(gateway='whatsapp', result='invalid_sig').inc()
            return Response(status=403)

        # Phase 4: Process each message.
        for entry in payload.get('entry', []):
            for change in entry.get('changes', []):
                value        = change.get('value', {})
                msg_phone_id = value.get('metadata', {}).get('phone_number_id', '')
                for message in value.get('messages', []) or []:
                    self._process_with_idempotency(message, msg_phone_id)
                for status in value.get('statuses', []) or []:      # FBG-018: delivery ticks
                    try:
                        from .statuses import apply as apply_status
                        apply_status(status)
                    except Exception:
                        logger.warning('wa.status_update_failed', exc_info=True)

        return Response({'status': 'ok'})

    @staticmethod
    def _secret_for(phone_number_id: str) -> str:
        from .numbers import org_for_number
        org = org_for_number(phone_number_id)
        cfg = (OrgWhatsAppConfig.objects.filter(organization=org, phone_number_id=phone_number_id,
                                                is_active=True).first() if org is not None else None)
        return cfg.app_secret if cfg is not None and cfg.app_secret else settings.WA_APP_SECRET

    @staticmethod
    def _is_signature_valid(body: bytes, signature: str, secret: str) -> bool:
        if not secret:
            if settings.DEBUG:
                return True
            logger.error("WA webhook: no app_secret configured — rejecting all requests")
            return False
        if not signature.startswith('sha256='):
            return False
        expected = 'sha256=' + hmac.new(
            secret.encode(),
            body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    # Max messages processed per phone number per minute. Excess are dropped
    # silently (Meta still gets 200 so it won't retry).
    _RATE_LIMIT_PER_MIN: int = getattr(settings, 'WA_RATE_LIMIT_PER_MINUTE', 15)

    @staticmethod
    def _is_phone_rate_limited(phone: str, limit: int) -> bool:
        minute = int(time.time() // 60)
        key = f"wa:rate:{phone}:{minute}"
        cache.add(key, 0, 70)   # initialise to 0 with 70 s TTL if key is new
        try:
            count = cache.incr(key)
        except ValueError:
            count = 1
        return count > limit

    @classmethod
    def _process_with_idempotency(cls, message: dict, phone_number_id: str = ''):
        from apps.core.metrics import webhook_events_total

        def count(result):
            webhook_events_total.labels(gateway='whatsapp', result=result).inc()

        msg_id = message.get('id')
        phone  = message.get('from')
        if not msg_id or not phone:
            count('bad_payload')
            return

        # Gateway-level rate limit: drop obvious floods before queuing a task
        if cls._is_phone_rate_limited(phone, cls._RATE_LIMIT_PER_MIN):
            logger.warning("WA gateway rate limit for phone %s — dropped msg %s", phone, msg_id)
            count('rate_limited')
            return

        # Atomic 48h idempotency guard: cache.add returns False if key already exists.
        # Set before dispatch so Meta retries (arriving before task runs) are dropped.
        idem_key = f"wa:processed:{msg_id}"
        if not cache.add(idem_key, True, 60 * 60 * 48):
            logger.info("Duplicate WA message %s — skipping", msg_id)
            count('duplicate')
            return

        from .tasks import process_incoming_whatsapp_task
        otel_ctx = getattr(_trace_context, "current", "")
        try:
            # received_at: wall clock, for the queue-delay SLO (ADR-050).
            process_incoming_whatsapp_task.delay(message, phone_number_id, otel_context=otel_ctx,
                                                 received_at=time.time())
            count('ok')
        except Exception:
            count('enqueue_error')
            # T-1020: the message never reached the broker. Release the key so
            # Meta's re-delivery (triggered by the 500) is processed, not dropped.
            try:
                cache.delete(idem_key)
            except Exception:
                logger.exception("WA webhook: could not release idempotency key %s", idem_key)
            logger.exception("WA webhook: dispatch failed for msg %s — returning 500 for Meta retry", msg_id)
            raise


# ── Notifications / WhatsApp history (admin/agent/developer) ─────────────────

class _IsDashboard(IsAuthenticated):
    def has_permission(self, request, view):
        from apps.core.scope import CHAT_ADMINS, admin_may_call, is_dashboard_user
        return (super().has_permission(request, view) and is_dashboard_user(request.user)
                and admin_may_call(request, CHAT_ADMINS, write=CHAT_ADMINS))       # KI-159; control: actionable_sessions


class NotificationListView(APIView):
    """
    GET /notifications/
    Returns paginated WhatsApp sessions with metadata.
    Admins see all; agents see sessions for their assigned leads only;
    developers see sessions for their org leads.

    Query params:
      phone=<number>   — filter by phone (prefix match)
      state=<state>    — filter by session state
      limit=<n>        — page size (default 50, max 200)
      offset=<n>       — offset for pagination
    """
    permission_classes = [_IsDashboard]

    @API.sessions
    def get(self, request):
        from .control import visible_sessions
        # FBG-059: scoped by session.user / organization (membership rules, FBG-002), not phone spelling
        qs = visible_sessions(request.user).select_related('user', 'controlled_by').order_by('-last_message_at')

        # People who stopped sharing their number are listed without it (KI-074).
        hidden = _hidden_phones(request.user)
        # Filters
        if phone := request.query_params.get('phone'):
            qs = qs.filter(phone__startswith=phone.lstrip('+')).exclude(phone__in=hidden)
        if state := request.query_params.get('state'):
            qs = qs.filter(state=state)

        # Pagination
        from apps.core.query_params import limit_offset
        limit, offset = limit_offset(request.query_params, default=50, maximum=200)
        total  = qs.count()
        page   = qs[offset: offset + limit]

        results = [
            {
                'id':             str(s.id),
                'phone':          None if s.phone in hidden else s.phone,
                'user_id':        str(s.user_id) if s.user_id else None,
                'state':          s.state,
                'message_count':  s.message_count,
                'started_at':     s.started_at.isoformat(),
                'last_message_at': s.last_message_at.isoformat(),
                **_control_fields(s),
            }
            for s in page
        ]

        return Response({
            'count':   total,
            'limit':   limit,
            'offset':  offset,
            'results': results,
        })


def _hidden_phones(user) -> set:
    from apps.leads.privacy import withheld_phones
    from apps.leads.scope import scope_leads
    from apps.leads.models import Lead
    if getattr(user, 'role', None) == 'admin':
        return set()
    return withheld_phones(scope_leads(user, Lead.objects.all()))


def _control_fields(session) -> dict:
    from .control import state
    data = state(session)
    data.pop('session_id', None)
    return {'conversation_mode': session.conversation_mode, **data}


class NotificationDetailView(APIView):
    """
    GET /notifications/<session_id>/
    Returns full message thread for a WhatsApp session.

    Query params:
      direction=inbound|outbound
      limit=<n>  (default 100, max 500)
      offset=<n>
    """
    permission_classes = [_IsDashboard]

    @API.session
    def get(self, request, pk):
        from .control import visible_sessions
        session = visible_sessions(request.user).select_related('user', 'controlled_by').filter(pk=pk).first()
        if session is None:
            return Response({'detail': 'Not found.'}, status=404)

        from .history import session_log          # T-3100b: both logs
        msgs_qs = session_log(session).order_by('created_at', 'id')

        if direction := request.query_params.get('direction'):
            msgs_qs = msgs_qs.filter(direction=direction)

        from apps.core.query_params import limit_offset
        limit, offset = limit_offset(request.query_params, default=100, maximum=500)
        total  = msgs_qs.count()
        page   = list(msgs_qs[offset: offset + limit])
        from apps.leads.models import ConversationMessage as _CM
        statuses = {r[0]: (r[1], r[2], str(r[3]) if r[3] else None) for r in _CM.objects.filter(
            pk__in=[m.row_id for m in page]).values_list('pk', 'delivery_status', 'status_at', 'sender_id')}

        messages = [
            {
                'id':           str(m.row_id),
                'wa_message_id': m.wa_message_id,
                'direction':    m.direction,
                'msg_type':     m.msg_type,
                'body':         m.body,
                'media_url':    signed_url(m.media_url, IN_APP_TTL),          # owner 2026-12-15: private media
                'created_at':   m.created_at.isoformat(),
                'status':       statuses.get(m.row_id, ('', None))[0] or None,      # FBG-018
                'sender_id':    statuses.get(m.row_id, ('', None, None))[2],
            }
            for m in page
        ]

        return Response({
            'session': {
                'id':             str(session.id),
                'phone':          None if session.phone in _hidden_phones(request.user) else session.phone,
                'user_id':        str(session.user_id) if session.user_id else None,
                'state':          session.state,
                'message_count':  session.message_count,
                'started_at':     session.started_at.isoformat(),
                'last_message_at': session.last_message_at.isoformat(),
                **_control_fields(session),
            },
            'messages': {
                'count':   total,
                'limit':   limit,
                'offset':  offset,
                'results': messages,
            },
        })


# ── Organization WhatsApp Config API ──────────────────────────────────────────

def _get_org_for_wa(request):
    """
    Return (org, error_response). FBG-047 (owner 2026-12-02): only the organization's owners and
    org admins (or a platform admin acting for their own org) read or change WhatsApp settings.
    """
    from apps.core.scope import ADMINS, org_role
    org, role = org_role(request.user)
    if request.user.role == 'admin' and org is None:
        from apps.core.permissions import get_user_org
        org, role = get_user_org(request.user), 'owner'
    if role not in ADMINS and request.user.role != 'admin':
        return None, Response({'detail': 'Only the organization\'s owners and admins manage WhatsApp settings.',
                               'error_info': {'code': 'permission_denied'}}, status=403)
    if org is None:
        return None, Response({'detail': 'No organization linked to this account.'}, status=404)
    return org, None


class OrgWhatsAppConfigView(APIView):
    """
    GET  /whatsapp/config/  — fetch org's WA config (secrets masked as ••••••••)
    PATCH /whatsapp/config/ — partial update; sending ••••••••  leaves field unchanged
    """
    permission_classes = [IsAuthenticated]

    @API.config
    def get(self, request):
        org, err = _get_org_for_wa(request)
        if err:
            return err
        # FBG-047: reading never writes; no row yet → the defaults of an unsaved config
        config = OrgWhatsAppConfig.objects.filter(organization=org).first() or OrgWhatsAppConfig(organization=org)
        data = OrgWhatsAppConfigSerializer(config).data
        data['configured'] = config.pk is not None and not config._state.adding
        return Response(data)

    @API.config_update
    def patch(self, request):
        org, err = _get_org_for_wa(request)
        if err:
            return err
        config, _ = OrgWhatsAppConfig.objects.get_or_create(organization=org)
        had_number = config.phone_number_id
        serializer = OrgWhatsAppConfigSerializer(config, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        config.refresh_from_db()
        if had_number and not config.phone_number_id:      # FBG-070: removed → stops receiving on it
            from . import numbers
            numbers.release(org)

        if config.access_token and config.phone_number_id:
            from .tasks import push_wa_business_profile_to_meta
            push_wa_business_profile_to_meta.delay(str(org.pk))

        return Response(OrgWhatsAppConfigSerializer(config).data)


class OrgWhatsAppVerifyView(APIView):
    """
    POST /whatsapp/config/verify/
    Calls Meta Graph API with org credentials to confirm they are valid.
    """
    permission_classes = [IsAuthenticated]

    @API.verify
    def post(self, request):
        org, err = _get_org_for_wa(request)
        if err:
            return err
        try:
            config = org.whatsapp_config
        except OrgWhatsAppConfig.DoesNotExist:
            return Response({'ok': False, 'detail': 'No WhatsApp config set up yet.'}, status=400)

        if not config.access_token or not config.phone_number_id:
            return Response(
                {'ok': False, 'detail': 'Access token and Phone Number ID are required before verifying.'},
                status=400,
            )
        try:
            r = _http_requests.get(
                f"https://graph.facebook.com/v20.0/{config.phone_number_id}",
                headers={'Authorization': f'Bearer {config.access_token}'},
                timeout=10,
            )
            if r.status_code == 200:
                # FBG-070: with the account id saved, the number is also confirmed for incoming messages.
                if not config.waba_id:
                    return Response({'ok': True, 'receives_messages': bool(org.wa_phone_number_id) and
                                     org.wa_phone_number_id == config.phone_number_id,
                                     'detail': 'Connection verified. Save the WhatsApp Business Account ID and '
                                               'verify again to receive messages on this number.'})
                from . import numbers
                try:
                    numbers.confirm(org, config)
                except numbers.NumberError as exc:
                    return Response({'ok': False, 'receives_messages': False, 'detail': str(exc),
                                     'code': exc.code}, status=400)
                return Response({'ok': True, 'receives_messages': True,
                                 'detail': 'Connection verified successfully.'})
            return Response(
                {'ok': False, 'detail': f'Meta API returned HTTP {r.status_code}. Check your credentials.'},
                status=400,
            )
        except _http_requests.exceptions.Timeout:
            return Response({'ok': False, 'detail': 'Connection timed out reaching Meta API.'}, status=502)
        except Exception as exc:
            logger.warning('whatsapp.verify_failed org=%s error=%s', org.pk, type(exc).__name__)
            return Response({'ok': False, 'detail': 'Meta could not be reached.'}, status=502)


class OrgWhatsAppTestMessageView(APIView):
    """
    POST /whatsapp/config/test-message/
    Sends a test WhatsApp message to the requesting admin's phone number.
    """
    permission_classes = [IsAuthenticated]

    @API.test_message
    def post(self, request):
        org, err = _get_org_for_wa(request)
        if err:
            return err
        phone = request.user.phone
        if not phone:
            return Response({'ok': False, 'detail': 'Your account has no phone number set.'}, status=400)
        from .client import WhatsAppSendFailed, get_wa_client
        try:
            client = get_wa_client(org)
            # FBG-069: raises when WhatsApp did not take it (buffering would look like success).
            resp = client.send_text(
                phone,
                '✅ Test message from RealTron AI. Your WhatsApp integration is working correctly.',
                skip_window_check=True,
                buffer_on_failure=False,
            )
            if not (isinstance(resp, dict) and resp.get('messages')):
                raise WhatsAppSendFailed('not confirmed')
            return Response({'ok': True})
        except Exception as exc:
            logger.warning('whatsapp.test_message_failed org=%s error=%s', org.pk, type(exc).__name__)
            return Response({'ok': False, 'detail': 'WhatsApp did not accept the test message. Check the connection '
                             'details and try again.', 'code': 'whatsapp.send_failed'}, status=502)


class WaProfileSyncView(APIView):
    """
    POST /whatsapp/config/sync/
    Enqueues the Celery task that pushes business profile fields to Meta.
    Developer or admin only.
    """
    permission_classes = [IsAuthenticated]

    @API.sync
    def post(self, request):
        org, err = _get_org_for_wa(request)
        if err:
            return err

        try:
            cfg = OrgWhatsAppConfig.objects.get(organization=org)
        except OrgWhatsAppConfig.DoesNotExist:
            return Response({'detail': 'WhatsApp config not found.'}, status=404)

        if not cfg.access_token or not cfg.phone_number_id:
            return Response(
                {'detail': 'access_token and phone_number_id must be configured before syncing.'},
                status=400,
            )

        from .tasks import push_wa_business_profile_to_meta
        push_wa_business_profile_to_meta.delay(str(org.pk))

        return Response({
            'status':    'queued',
            'synced_at': cfg.meta_profile_synced_at,
        })


class TakeControlView(APIView):
    """
    POST — the caller handles the conversation (AGENT_MANAGED). 409 ``whatsapp.session_held`` when
    another member holds it; managers may pass ``{"force": true}``. Answers the control state (FBG-016).
    """
    permission_classes = [_IsDashboard]

    @API.take_control
    def post(self, request, session_id):
        from apps.core.errors import ApiError
        from apps.leads.models import LeadActivity
        from . import control
        session = control.actionable_sessions(request.user).filter(id=session_id).first()
        if session is None:
            return Response({"detail": "Not found."}, status=404)
        force = str((request.data or {}).get('force', '')).lower() in ('1', 'true') if isinstance(request.data, dict) else False
        try:
            control.take(session, request.user, force=force)
        except control.ControlError as exc:
            return Response({'detail': str(exc), 'error': str(exc), 'error_info': {'code': exc.code},
                             **exc.extra}, status=exc.status)
        lead = control.session_lead(session)
        if lead:
            agent = getattr(request.user, 'agent_profile', None)
            if agent is not None and lead.assigned_agent_id is None:
                lead.assigned_agent = agent
                lead.save(update_fields=["assigned_agent"])
            LeadActivity.objects.create(lead=lead, actor=request.user, action=LeadActivity.ActionType.HANDOVER,
                                        meta={"from": "AI", "to": str(request.user.id)})
        _legacy_broadcast(session, {
            "event": "session_taken", "session_id": str(session.id), "agent_id": str(request.user.id),
            "agent_name": getattr(request.user, 'name', None) or None,
        })
        return Response({"conversation_mode": "AGENT_MANAGED", "lock_ttl": control.LOCK_TTL,
                         **control.state(session)})


def _legacy_broadcast(session, payload):
    """The agent room's older event shape (``agent_message``), kept for current clients."""
    if not session.organization_id:
        return
    from apps.core import realtime
    realtime._send(realtime.org_group(session.organization_id), {**payload, "type": "agent_message"})


class ReleaseControlView(APIView):
    """
    POST — hand the conversation back to the AI. Whoever took control can always release it,
    as can the organization's managers (FBG-060); others get 403 ``whatsapp.not_controller``.
    """
    permission_classes = [_IsDashboard]

    @API.release_control
    def post(self, request, session_id):
        from apps.core.errors import ApiError
        from apps.leads.models import LeadActivity
        from . import control
        session = control.actionable_sessions(request.user).filter(id=session_id).first()
        if session is None:
            return Response({"detail": "Not found."}, status=404)
        try:
            control.release(session, request.user)
        except control.ControlError as exc:
            raise ApiError(str(exc), exc.code, exc.status) from None
        lead = control.session_lead(session)
        if lead:
            LeadActivity.objects.create(lead=lead, actor=request.user, action=LeadActivity.ActionType.HANDOVER,
                                        meta={"from": str(request.user.id), "to": "AI"})
        _legacy_broadcast(session, {"event": "session_released", "session_id": str(session.id),
                                    "released_by": str(request.user.id)})
        return Response({"conversation_mode": "AI_MANAGED", **control.state(session)})



class AgentTemplateSerializer(serializers.Serializer):
    name = serializers.CharField()
    language = serializers.CharField()
    category = serializers.CharField()
    body = serializers.CharField()
    value_count = serializers.IntegerField(help_text='How many {{n}} values the template needs')
    components = serializers.ListField(child=serializers.DictField())


class AgentTemplateListView(APIView):
    """
    GET /whatsapp/templates/ — templates team members may send from a lead (FBG-017, FBG-091):
    the active organization's Meta-approved templates without the marketing category.
    """
    permission_classes = [_IsDashboard]

    @extend_schema(responses={200: inline_serializer('AgentTemplateList', {
        'results': AgentTemplateSerializer(many=True)})})
    def get(self, request):
        from apps.core.permissions import get_user_org
        from apps.leads.messaging import agent_templates
        return Response({'results': agent_templates(get_user_org(request.user))})
