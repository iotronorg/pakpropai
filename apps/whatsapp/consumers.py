import json
import logging
import time

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)


def _visible_in_room(user, org_id, qs=None):
    """``visible_sessions`` for the room's organization: the socket carries no X-Organization-ID, so the
    room's organization is selected as the header would (a member of two organizations, FBG-092)."""
    from apps.core.context import _requested_org
    from apps.whatsapp.control import visible_sessions
    token = _requested_org.set(str(org_id))
    try:
        return list(visible_sessions(user, qs).filter(organization_id=org_id).values("id", "phone"))
    finally:
        _requested_org.reset(token)


class AgentRoomConsumer(AsyncWebsocketConsumer):
    """
    Real-time agent room for one organisation.
    Group name: org_{org_id}_agent_room

    QA-BE-029: chat events (``agent_message``, the chat list sent on connect) reach only those who may
    see the chat (``visible_sessions``: staff, the lead's agent, chat admins), as the HTTP inbox does;
    an open socket is checked again every ``RECHECK_SECONDS`` (account active, sign-in not ended, still
    a member) and closed with 4003 when that no longer holds.
    """
    RECHECK_SECONDS = 30

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def connect(self):
        user = self.scope.get("user")
        url_org_id = self.scope["url_route"]["kwargs"]["org_id"]

        # FBG-092: any organization the person is an active member of (not only the primary one).
        # Refusals are accepted first and then closed with 4003, so the browser can tell
        # "refused" from "server down" (a close before accept() is an HTTP 403 handshake failure).
        if not user or not getattr(user, "is_authenticated", False) or not await self._is_allowed(user, url_org_id):
            await self.accept()
            await self.close(code=4003)
            return

        self.org_id = url_org_id
        self.group_name = f"org_{url_org_id}_agent_room"
        self.user = user
        self.member_role = await self._member_role(user, url_org_id)
        self.user_group = f"user_{user.pk}"                # FBG-006: personal events (notifications)
        self.auth_token = self.scope.get("auth_token")
        self.checked_at = time.monotonic()

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.channel_layer.group_add(self.user_group, self.channel_name)
        await self.accept()

        # Send list of currently AGENT_MANAGED sessions on connect
        active = await self._get_active_sessions()
        await self.send(text_data=json.dumps({
            "type": "connected",
            "active_sessions": active,
        }))

    async def receive(self, text_data):
        if not await self._still_allowed():
            return
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return

        msg_type = data.get("type")

        if msg_type == "ping":
            session_id = data.get("session_id")
            if session_id:
                lock_key = f"wa:agent_lock:{session_id}"
                holder = cache.get(lock_key)
                if str(holder) == str(self.user.id):
                    cache.set(lock_key, str(self.user.id), timeout=180)
            await self.send(text_data=json.dumps({"type": "pong"}))

        elif msg_type == "send_message":
            await self._handle_send(data)

        elif msg_type == "presence":                       # FBG-026: viewing / typing / left
            await self._presence(data)

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        if hasattr(self, "user_group"):
            await self.channel_layer.group_discard(self.user_group, self.channel_name)
        if getattr(self, "presence_session", None):
            await self._presence({"session_id": self.presence_session, "state": "left"})
        # Redis lock drains via TTL — Celery revert task handles DB cleanup

    # ── Group message handler (called by channel_layer.group_send) ─────────────

    async def agent_message(self, event):
        if not await self._still_allowed():
            return
        session_id = event.get("session_id")              # QA-BE-029: was sent to every member
        if not session_id or not await self._may_see_session(session_id):
            return
        await self.send(text_data=json.dumps(event))

    async def realtime_event(self, message):
        """FBG-006: ``{type, org_id, at, data}`` for the listed users and, when ``staff``, the org's STAFF."""
        from apps.core.scope import STAFF
        if not await self._still_allowed():
            return
        user_id = str(self.user.pk)
        allowed = (self.user.role == "admin" or user_id in message.get("users", ())
                   or (message.get("staff") and self.member_role in STAFF))
        if not allowed and message.get("visible_session"):      # presence: anyone who sees the chat
            allowed = await self._may_see_session(message["visible_session"])
        if not allowed:
            return
        await self.send(text_data=json.dumps(message["event"], default=str))

    async def _presence(self, data):
        from apps.core import presence
        session_id = str(data.get("session_id") or "")
        state = data.get("state")
        if not session_id or state not in presence.STATES:
            return
        if not await self._may_see_session(session_id):
            return
        self.presence_session = None if state == "left" else session_id
        viewers = await sync_to_async(presence.mark)(session_id, self.user, state)
        await self.channel_layer.group_send(self.group_name, {
            "type": "realtime.event", "users": [], "staff": True, "visible_session": session_id,
            "event": {"type": "presence.changed", "org_id": self.org_id, "at": timezone.now().isoformat(),
                      "data": {"session_id": session_id, "user_id": str(self.user.pk),
                               "name": getattr(self.user, "name", "") or None, "state": state,
                               "viewers": viewers}},
        })

    @sync_to_async
    def _may_see_session(self, session_id):
        import uuid
        from apps.whatsapp.models import WhatsAppSession
        try:
            uuid.UUID(str(session_id))
        except ValueError:
            return False
        return bool(_visible_in_room(self.user, self.org_id, WhatsAppSession.objects.filter(pk=session_id)))

    @sync_to_async
    def _member_role(self, user, org_id):
        from apps.organizations.models import OrganizationMembership
        return (OrganizationMembership.objects.filter(user=user, organization_id=org_id, is_active=True)
                .values_list("role", flat=True).first())

    # ── Private helpers ────────────────────────────────────────────────────────

    async def _still_allowed(self) -> bool:
        """QA-BE-029: at most every ``RECHECK_SECONDS``; closes the socket (4003) when access ended."""
        if not hasattr(self, "org_id"):
            return False
        if time.monotonic() - self.checked_at < self.RECHECK_SECONDS:
            return True
        self.checked_at = time.monotonic()
        user = await self._reload_user()
        if user is None or not await self._is_allowed(user, self.org_id):
            await self.close(code=4003)
            return False
        self.user = user
        self.member_role = await self._member_role(user, self.org_id)
        return True

    @sync_to_async
    def _reload_user(self):
        from django.contrib.auth import get_user_model
        from apps.whatsapp.middleware import session_still_open
        if not session_still_open(self.user.pk, self.auth_token):
            return None
        return get_user_model().objects.filter(pk=self.user.pk).first()

    @sync_to_async
    def _is_allowed(self, user, org_id):
        # Super, ops and support admins can join any room (KI-159)
        if user.role == "admin":
            from apps.core.scope import CHAT_ADMINS, is_admin_for
            return is_admin_for(user, CHAT_ADMINS)
        # Agent or developer must be an active member of this org
        from apps.organizations.models import OrganizationMembership
        return OrganizationMembership.objects.filter(
            user=user,
            organization_id=org_id,
            is_active=True,
        ).exists()

    @sync_to_async
    def _get_active_sessions(self):
        from apps.leads.privacy import hidden_session_phones
        from apps.whatsapp.models import WhatsAppSession
        qs = _visible_in_room(self.user, self.org_id, WhatsAppSession.objects.filter(     # QA-BE-029
            conversation_mode="AGENT_MANAGED"))
        hidden = hidden_session_phones([s["phone"] for s in qs], self.org_id)    # KI-083
        return [{"session_id": str(s["id"]), "phone": None if s["phone"] in hidden else s["phone"]} for s in qs]

    async def _handle_send(self, data):
        session_id = data.get("session_id", "")
        body = data.get("body", "").strip()
        if not session_id or not body:
            return

        lock_key = f"wa:agent_lock:{session_id}"
        holder = cache.get(lock_key)
        if str(holder) != str(self.user.id):
            await self.send(text_data=json.dumps({
                "type": "error",
                "detail": "You do not hold the lock for this session.",
            }))
            return

        await self._send_whatsapp(session_id, body)

    @sync_to_async
    def _send_whatsapp(self, session_id, body):
        from apps.whatsapp.models import WhatsAppSession
        from apps.whatsapp.client import get_wa_client
        from apps.whatsapp.history import fallback_id, record
        try:
            session = WhatsAppSession.objects.select_related("organization").get(id=session_id)
            wa_client = get_wa_client(session.organization)
            response = wa_client.send_text(session.phone, body)
            wa_msg_id = (response.get("messages") or [{}])[0].get("id", "")
            # T-3100b: one row in the message log, with the agent as sender (was: the
            # WhatsApp log only, under a fixed fallback id per session).
            record(session, direction="outbound", body=body, wa_message_id=wa_msg_id or fallback_id("agent"),
                   sender=self.user)
        except Exception:
            logger.exception("AgentRoomConsumer._send_whatsapp failed")


class AgentCopilotConsumer(AsyncWebsocketConsumer):
    """
    Read-only AI co-pilot WebSocket for a single AGENT_MANAGED session.

    URL:   ws/agent/copilot/session/<session_id>/
    Group: copilot_{org_id}_{session_id}

    On connect:  set session.copilot_active = True
    On disconnect: set session.copilot_active = False once no connection is left (counted, FBG-154)
    On copilot_update event: broadcast recommendations JSON to the connected agent

    FBG-154: only the team member who holds the chat (``controlled_by``, set by ``take-control/``, which
    applies the lead's-agent-or-staff rule) may connect; a connection whose person no longer holds the
    chat is closed (4003) at its next update.
    """
    CONN_TTL = 12 * 60 * 60

    async def connect(self):
        user = self.scope.get("user")
        if not user or not getattr(user, "is_authenticated", False):
            await self.close(code=4003)
            return

        session_id = self.scope["url_route"]["kwargs"]["session_id"]
        session = await self._get_session(session_id)

        if session is None:
            await self.close(code=4003)
            return

        # Verify conversation mode
        if session.conversation_mode != "AGENT_MANAGED":
            await self.close(code=4003)
            return

        # Verify user belongs to the session's org (or is platform admin)
        allowed = await self._is_allowed(user, session)
        if not allowed:
            await self.close(code=4003)
            return

        self.session_id = str(session.id)
        self.org_id     = str(session.organization_id)
        self.user_id    = user.pk
        self.group_name = f"copilot_{self.org_id}_{self.session_id}"

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self._count(+1)
        await self._set_copilot_active(session_id, True)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        if hasattr(self, "session_id"):
            left = await self._count(-1)
            if left <= 0:                       # FBG-154: one person leaving no longer turns it off for others
                await self._set_copilot_active(self.session_id, False)

    # ── Group event handler ───────────────────────────────────────────────────

    async def copilot_update(self, event):
        if not await self._still_holder():      # FBG-154: control moved to someone else (or back to the AI)
            await self.close(code=4003)
            return
        await self.send(text_data=json.dumps(event))

    # ── Helpers ───────────────────────────────────────────────────────────────

    @sync_to_async
    def _get_session(self, session_id):
        from apps.whatsapp.models import WhatsAppSession
        try:
            return WhatsAppSession.objects.select_related("organization").get(id=session_id)
        except WhatsAppSession.DoesNotExist:
            return None

    @sync_to_async
    def _is_allowed(self, user, session):
        """FBG-154: the holder of the chat only (was: any active member of the organization, or any admin)."""
        return bool(session.organization_id) and session.controlled_by_id == user.pk

    @sync_to_async
    def _still_holder(self):
        from apps.whatsapp.models import WhatsAppSession
        return WhatsAppSession.objects.filter(id=self.session_id, conversation_mode="AGENT_MANAGED",
                                              controlled_by_id=self.user_id).exists()

    @sync_to_async
    def _count(self, step: int) -> int:
        """Open copilot connections of this chat (FBG-154), kept in the cache for ``CONN_TTL``."""
        from django.core.cache import cache
        key = f"copilot:conns:{self.session_id}"
        cache.add(key, 0, timeout=self.CONN_TTL)
        try:
            n = cache.incr(key, step) if step > 0 else cache.decr(key, -step)
        except ValueError:                      # expired between add and incr
            cache.set(key, max(step, 0), timeout=self.CONN_TTL)
            n = max(step, 0)
        cache.touch(key, self.CONN_TTL)
        if n <= 0:
            cache.delete(key)
        return n

    @sync_to_async
    def _set_copilot_active(self, session_id, value: bool):
        from apps.whatsapp.models import WhatsAppSession
        WhatsAppSession.objects.filter(id=session_id).update(copilot_active=value)
