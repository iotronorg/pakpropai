"""KI-152: a voice call's context carries the lead's chat history from the one message log (ADR-064),
limited to the lead's own organization (ADR-100). Before the fix the import of a removed model failed
silently and every call started with an empty history."""
import uuid
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.voice.ai_processor import AIVoiceProcessor
from apps.voice.models import VoiceCallSession
from apps.whatsapp.history import record
from apps.whatsapp.models import WhatsAppSession
from tests.factories import make_developer, make_lead, make_org, make_user
from tests.test_runtime import LOCMEM

PHONE = '+923001114455'


@override_settings(CACHES=LOCMEM)
class VoiceContextHistoryTest(TestCase):
    def setUp(self):
        cache.clear()
        _, self.org_a = make_developer(org=make_org(name='A'))
        _, self.org_b = make_developer(org=make_org(name='B'))
        self.person = make_user(phone=PHONE)
        self.lead_a = make_lead(self.person, self.org_a)
        make_lead(self.person, self.org_b)
        self.on_a = WhatsAppSession.objects.create(phone=PHONE.lstrip('+'), user=self.person, organization=self.org_a)
        self.on_b = WhatsAppSession.objects.create(phone=PHONE.lstrip('+'), user=self.person, organization=self.org_b)

    def say(self, session, direction, body):
        record(session, direction=direction, body=body, wa_message_id=uuid.uuid4().hex)

    def context(self, lead):
        call = VoiceCallSession.objects.create(call_sid=f'CA_{uuid.uuid4().hex[:10]}', organization=lead.organization,
                                               lead=lead, from_phone=PHONE, to_phone='+15559999999')
        with patch('apps.properties.recommendations.recommend_for_lead', return_value=[]):
            return AIVoiceProcessor.build_voice_context(call)

    def test_history_is_the_lead_organizations_chat_oldest_first(self):
        self.say(self.on_a, 'inbound', 'is the flat in DHA available?')
        self.say(self.on_a, 'outbound', 'Yes, viewings on Saturday.')
        ctx = self.context(self.lead_a)
        self.assertEqual(ctx['wa_history'], [
            {'role': 'user', 'content': 'is the flat in DHA available?'},
            {'role': 'assistant', 'content': 'Yes, viewings on Saturday.'},
        ])

    def test_another_organizations_chat_is_left_out(self):
        self.say(self.on_a, 'inbound', 'hello A')
        self.say(self.on_b, 'inbound', 'my offer to B is 40m')
        contents = [m['content'] for m in self.context(self.lead_a)['wa_history']]
        self.assertEqual(contents, ['hello A'])

    def test_only_the_latest_messages(self):
        for i in range(25):
            self.say(self.on_a, 'inbound', f'm{i}')
        history = self.context(self.lead_a)['wa_history']
        self.assertEqual(len(history), 20)
        self.assertEqual(history[-1]['content'], 'm24')

    def test_snapshot_is_json(self):
        self.say(self.on_a, 'inbound', 'hi')
        ctx = self.context(self.lead_a)
        VoiceCallSession.objects.filter(lead=self.lead_a).update(ai_context_snapshot=ctx)   # as the webhook does
        self.assertEqual(VoiceCallSession.objects.get(lead=self.lead_a).ai_context_snapshot['wa_history'][0]['content'], 'hi')
