"""KI-146 (owner 2026-12-11): an organization sees a person's WhatsApp chats on its own number only,
never their chats with another organization's number, even when the person is a lead of both."""
import uuid

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.whatsapp.control import visible_sessions
from apps.whatsapp.history import record
from apps.whatsapp.models import WhatsAppSession
from tests.factories import make_agent, make_developer, make_lead, make_org, make_user
from tests.test_runtime import LOCMEM

PHONE = '+923001112233'


def api(user, org):
    c = APIClient()
    c.force_authenticate(user)
    c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=LOCMEM)
class SharedBuyerTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner_a, self.org_a = make_developer(org=make_org(name='A'))
        self.owner_b, self.org_b = make_developer(org=make_org(name='B'))
        self.agent_user, self.agent = make_agent(org=self.org_a, is_active=True)
        self.person = make_user(phone=PHONE, name='Sara Khan')
        lead_a = make_lead(self.person, self.org_a, assigned_agent=self.agent)
        make_lead(self.person, self.org_b)
        self.assertNotEqual(lead_a.source, 'manual')                   # a lead the person started
        self.on_a = self.session(self.org_a, 'hello A')
        self.on_b = self.session(self.org_b, 'my offer to B is 40m')

    def session(self, org, body):
        s = WhatsAppSession.objects.create(phone=PHONE.lstrip('+'), user=self.person, organization=org)
        record(s, direction='inbound', body=body, wa_message_id=uuid.uuid4().hex)
        return s

    def test_staff_see_their_own_number_only(self):
        self.assertEqual(set(visible_sessions(self.owner_a)), {self.on_a})
        self.assertEqual(set(visible_sessions(self.owner_b)), {self.on_b})

    def test_assigned_agent_sees_their_own_number_only(self):
        self.assertEqual(set(visible_sessions(self.agent_user)), {self.on_a})

    def test_inbox_does_not_show_the_other_agencys_chat(self):
        for user in (self.owner_a, self.agent_user):
            body = api(user, self.org_a).get('/api/v1/inbox/').content.decode()
            self.assertNotIn(str(self.on_b.pk), body)
            self.assertNotIn('40m', body)

    def test_cannot_take_control_of_the_other_agencys_chat(self):
        r = api(self.owner_a, self.org_a).post(
            f'/api/v1/whatsapp/sessions/{self.on_b.pk}/take-control/', {}, format='json')
        self.assertIn(r.status_code, (403, 404))

    def test_platform_admin_still_sees_all(self):
        admin = make_user(role='admin', is_staff=True)
        self.assertEqual(set(visible_sessions(admin)), {self.on_a, self.on_b})
