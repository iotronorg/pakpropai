"""
QA-BE-029: the agent room socket (``/ws/agent/org/{id}/``) followed weaker rules than the HTTP API.

(a) Sign-in: any validly signed access token opened a socket, also of a deactivated account, a signed-out
    session, a sign-in that skipped the second factor, or a one-page link token.
(b) Chat events: ``agent_message`` (client message text and phone number) and the chat list sent on
    connect went to every member of the organization, viewers and unassigned agents included; the HTTP
    inbox shows a chat only to staff, the lead's agent and chat admins (``visible_sessions``).
(c) An open socket was never checked again: removed members and signed-out sessions kept receiving.
"""
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.organizations.models import OrganizationMembership as M
from apps.whatsapp.consumers import AgentRoomConsumer
from apps.whatsapp.models import WhatsAppSession
from tests.factories import make_agent, make_developer, make_lead, make_membership, make_user
from tests.test_runtime import LOCMEM

INMEMORY = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}


@override_settings(CACHES=LOCMEM, CHANNEL_LAYERS=INMEMORY)
class SocketSignInTest(TransactionTestCase):
    """(a) the handshake applies the HTTP authentication's rules."""

    def setUp(self):
        self.owner, self.org = make_developer()

    def connects(self, token) -> bool:
        async def run():
            from config.asgi import application
            comm = WebsocketCommunicator(application, f'/ws/agent/org/{self.org.id}/?token={token}')
            ok, code = await comm.connect()
            if ok:
                msg = await comm.receive_output(timeout=2)
                ok = msg['type'] == 'websocket.send'
            await comm.disconnect()
            return ok
        return async_to_sync(run)()

    def test_a_plain_token_still_connects(self):                     # control
        self.assertTrue(self.connects(AccessToken.for_user(self.owner)))

    def test_deactivated_account_refused(self):
        token = AccessToken.for_user(self.owner)
        self.owner.is_active = False
        self.owner.save(update_fields=['is_active'])
        self.assertFalse(self.connects(token))

    def test_signed_out_session_refused(self):
        from apps.users import sessions
        from apps.users.models import UserSession
        refresh = RefreshToken.for_user(self.owner)
        sessions.start(self.owner, refresh)
        access = refresh.access_token
        self.assertTrue(self.connects(access))
        sessions.end(UserSession.objects.filter(user=self.owner))
        self.assertFalse(self.connects(access))

    def test_token_without_the_second_factor_refused(self):
        self.owner.mfa_enabled = True
        self.owner.save(update_fields=['mfa_enabled'])
        token = AccessToken.for_user(self.owner)
        self.assertFalse(self.connects(token))
        token['mfa'] = True
        self.assertTrue(self.connects(token))

    def test_one_page_link_token_refused(self):
        token = AccessToken.for_user(self.owner)
        token['link_scope'] = 'report'
        self.assertFalse(self.connects(token))


@override_settings(CACHES=LOCMEM, CHANNEL_LAYERS=INMEMORY)
class RoomEventScopeTest(TransactionTestCase):
    """(b) chat events reach those who may see the chat; (c) an open socket is checked again."""

    def setUp(self):
        self.owner, self.org = make_developer()
        self.viewer = make_user()
        make_membership(self.viewer, self.org, role=M.Role.VIEWER)
        self.agent_user, self.agent = make_agent(org=self.org)
        self.other_agent_user, _ = make_agent(org=self.org)
        client = make_user()
        make_lead(client, org=self.org, assigned_agent=self.agent)
        self.chat = WhatsAppSession.objects.create(phone='+923001112233', user=client, organization=self.org,
                                                   conversation_mode='AGENT_MANAGED')

    async def _open(self, user):
        from config.asgi import application
        comm = WebsocketCommunicator(application, f'/ws/agent/org/{self.org.id}/?token={AccessToken.for_user(user)}')
        ok, _ = await comm.connect()
        assert ok
        hello = await comm.receive_json_from(timeout=2)
        return comm, hello

    async def _broadcast(self):
        await get_channel_layer().group_send(f'org_{self.org.id}_agent_room', {
            'type': 'agent_message', 'event': 'inbound_message', 'session_id': str(self.chat.id),
            'phone': self.chat.phone, 'message': {'text': 'my ID card number is …'}})

    def received(self, user) -> tuple[list, bool]:
        """(chat ids in the connect list, whether the inbound message arrived)."""
        async def run():
            comm, hello = await self._open(user)
            await self._broadcast()
            got = not await comm.receive_nothing(timeout=0.3)
            await comm.disconnect()
            return [s['session_id'] for s in hello['active_sessions']], got
        return async_to_sync(run)()

    def test_staff_and_the_leads_agent_see_the_chat(self):            # control
        self.assertEqual(self.received(self.owner), ([str(self.chat.id)], True))
        self.assertEqual(self.received(self.agent_user), ([str(self.chat.id)], True))

    def test_viewer_gets_neither_list_nor_messages(self):
        self.assertEqual(self.received(self.viewer), ([], False))

    def test_other_agent_gets_neither_list_nor_messages(self):
        self.assertEqual(self.received(self.other_agent_user), ([], False))

    def test_member_of_two_orgs_is_judged_by_the_rooms_org(self):
        other_owner, other_org = make_developer(org_name='Other')
        make_membership(self.owner, other_org, role=M.Role.VIEWER)      # primary org stays self.org …
        make_membership(other_owner, self.org, role=M.Role.ORG_ADMIN)   # … staff here, owner elsewhere
        self.assertEqual(self.received(other_owner), ([str(self.chat.id)], True))

    def _after_change(self, change):
        async def run():
            comm, _ = await self._open(self.owner)
            await self._broadcast()
            self.assertEqual((await comm.receive_json_from(timeout=2))['event'], 'inbound_message')
            from asgiref.sync import sync_to_async
            await sync_to_async(change)()
            with patch.object(AgentRoomConsumer, 'RECHECK_SECONDS', 0):
                await self._broadcast()
                out = await comm.receive_output(timeout=2)
            await comm.disconnect()
            return out
        return async_to_sync(run)()

    def test_removed_member_is_closed(self):
        out = self._after_change(lambda: M.objects.filter(user=self.owner).update(is_active=False))
        self.assertEqual((out['type'], out.get('code')), ('websocket.close', 4003))

    def test_deactivated_account_is_closed(self):
        out = self._after_change(lambda: type(self.owner).objects.filter(pk=self.owner.pk).update(is_active=False))
        self.assertEqual((out['type'], out.get('code')), ('websocket.close', 4003))
