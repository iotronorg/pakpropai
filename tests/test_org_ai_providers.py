"""
ADR-115 — an organization's own AI provider: resolution and isolation, the five adapters' wire format, the
settings API, key and address safety, and every feature that calls a model.

The network is a fake at ``apps.core.outbound.bounded`` (one real local server in ``AddressTest``).
"""
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from apps.ai import embeddings, kill_switch, llm, providers as P
from apps.ai.backends import errors as E
from apps.ai.backends.base import ToolCall
from apps.ai.models import AIInteraction, AIProviderConfig, KnowledgeChunk
from apps.ai.tool_registry import ToolSpec
from apps.core import outbound
from apps.core.models import AuditEvent
from apps.notifications.models import Notification
from tests.factories import make_agent, make_developer, make_property

V1 = '/api/v1/ai/providers/'
KEY_A, KEY_B = 'sk-aaaaaaaaaaaaaaaaaaaaAAA1', 'sk-ant-bbbbbbbbbbbbbbbbbbbbBBB2'


def openai_reply(text='OK', tool=None, **message):
    if tool:
        message['tool_calls'] = [{'id': 't1', 'type': 'function', 'function': {'name': tool, 'arguments': '{"x": 1}'}}]
    return {'choices': [{'message': {'role': 'assistant', 'content': text, **message}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 4}}


def claude_reply(text='OK', **extra):
    return {'content': [{'type': 'thinking', 'thinking': '', 'signature': 's'}, {'type': 'text', 'text': text}],
            'stop_reason': 'end_turn', 'usage': {'input_tokens': 9, 'output_tokens': 3}, **extra}


class Net:
    """Answers provider calls and records them."""

    def __init__(self):
        self.calls, self.routes = [], {}

    def on(self, host, *answers):
        self.routes[host] = list(answers)

    def __call__(self, method, url, *, timeout, max_bytes, guarded=True, headers=None, **kw):
        host = url.split('/')[2]
        self.calls.append(SimpleNamespace(method=method, url=url, host=host, headers=headers or {}, guarded=guarded, **kw))
        answers = self.routes.get(host)
        if not answers:
            raise ConnectionError('no route')
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        status, body = answer if isinstance(answer, tuple) else (200, answer)
        return status, json.dumps(body).encode(), {}

    def hosts(self):
        return [c.host for c in self.calls]


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.user_a, self.org_a = make_developer(org_name='Org A')
        self.user_b, self.org_b = make_developer(org_name='Org B')
        self.net = Net()
        for p in (patch('apps.core.outbound.bounded', self.net), patch('apps.ai.backends.wire.time.sleep')):
            p.start()
            self.addCleanup(p.stop)
        self.net.on('api.openai.com', openai_reply('from openai'))
        self.net.on('api.anthropic.com', claude_reply('from claude'))
        self.net.on('api.deepseek.com', openai_reply('from deepseek'))

    def use(self, org, provider, key=KEY_A, model='m-1', **kw):
        return AIProviderConfig.objects.create(organization=org, provider=provider, api_key=key, model=model,
                                               is_active=True, status='connected', **kw)

    def api(self, user, org=None):
        c = APIClient()
        c.force_authenticate(user)
        if org is not None:
            c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
        return c


class ResolutionTest(Base):
    def test_two_organizations_use_their_own_provider_and_key(self):
        self.use(self.org_a, 'openai', KEY_A)
        self.use(self.org_b, 'claude', KEY_B)
        a = llm.complete('fraud.check', {'query': 'q'}, organization=self.org_a)
        b = llm.complete('fraud.check', {'query': 'q'}, organization=self.org_b)
        self.assertEqual((a.text, a.provider, b.text, b.provider), ('from openai', 'openai', 'from claude', 'claude'))
        first, second = self.net.calls
        self.assertEqual((first.host, first.headers['Authorization']), ('api.openai.com', f'Bearer {KEY_A}'))
        self.assertEqual((second.host, second.headers['x-api-key']), ('api.anthropic.com', KEY_B))
        self.assertNotIn(KEY_B, str(first.headers) + json.dumps(first.json))
        rows = {r.organization_id: (r.provider, r.own_provider) for r in AIInteraction.objects.all()}
        self.assertEqual(rows, {self.org_a.pk: ('openai', True), self.org_b.pk: ('claude', True)})

    def test_switching_applies_to_the_next_call_and_only_there(self):
        c = self.use(self.org_a, 'openai')
        self.use(self.org_b, 'claude')
        llm.complete_text('x', organization=self.org_a)
        AIProviderConfig.objects.filter(pk=c.pk).update(is_active=False)
        self.use(self.org_a, 'deepseek')
        llm.complete_text('x', organization=self.org_a)
        llm.complete_text('x', organization=self.org_b)
        self.assertEqual(self.net.hosts(), ['api.openai.com', 'api.deepseek.com', 'api.anthropic.com'])

    def test_without_a_choice_the_platform_answers(self):
        self.use(self.org_b, 'claude')
        with patch.object(llm, '_candidates', return_value=[]), self.assertRaises(llm.LLMUnavailable):
            llm.complete_text('x', organization=self.org_a)
        self.assertEqual(self.net.calls, [])

    def test_no_failover_to_the_platform(self):
        self.use(self.org_a, 'openai')
        self.net.on('api.openai.com', (401, {'error': {'message': f'Incorrect API key {KEY_A}'}}))
        with patch.object(llm, '_candidates') as platform, self.assertLogs('apps.ai.llm', 'WARNING') as logs, \
                self.assertRaises(llm.LLMUnavailable) as ctx:
            llm.complete_text('x', organization=self.org_a)
        platform.assert_not_called()
        self.assertEqual(str(ctx.exception), 'openai: auth')
        self.assertNotIn(KEY_A[:10], ''.join(logs.output))
        self.assertIsNone(ctx.exception.__cause__)

    def test_the_surrounding_turn_names_the_organization(self):
        self.use(self.org_a, 'openai')
        with kill_switch.scope(self.org_a):
            self.assertEqual(llm.complete_text('x').provider, 'openai')
        self.assertIsNone(P.active())

    def test_trust_checks_stay_on_the_platform(self):
        self.use(self.org_a, 'openai')
        for name in P.PLATFORM_CHECKS:
            self.assertIsNone(P.for_prompt(name, self.org_a))
        self.assertIsNotNone(P.for_prompt('document.ocr.whatsapp', self.org_a))
        with patch.object(llm, '_candidates', return_value=[]), self.assertRaises(llm.LLMUnavailable):
            llm.vision('image.review', b'x', 'image/png', organization=self.org_a)
        from apps.ai.scoring import score_property
        with patch.object(llm, '_candidates', return_value=[]), self.assertRaises(llm.LLMUnavailable):
            score_property(make_property(org=self.org_a))
        self.assertEqual(self.net.calls, [])

    def test_a_lookup_failure_is_not_a_reason_to_use_the_platform(self):
        with patch.object(P, 'active', side_effect=RuntimeError('db')), patch.object(llm, '_candidates') as platform:
            with self.assertRaises(RuntimeError):
                llm.complete_text('x', organization=self.org_a)
        platform.assert_not_called()

    def test_cached_answers_are_not_shared(self):
        self.use(self.org_a, 'openai')
        self.use(self.org_b, 'deepseek')
        self.assertEqual(llm.complete_text('x', organization=self.org_a, cache_ttl=60).text, 'from openai')
        self.assertEqual(llm.complete_text('x', organization=self.org_b, cache_ttl=60).text, 'from deepseek')
        self.assertEqual(llm.complete_text('x', organization=self.org_a, cache_ttl=60).provider, 'cache')

    def test_the_kill_switch_still_wins(self):
        self.use(self.org_a, 'openai')
        kill_switch.stop(reason='x', organization=self.org_a)
        with self.assertRaises(llm.AIStopped):
            llm.complete_text('x', organization=self.org_a)
        self.assertEqual(self.net.calls, [])

    def test_at_most_one_in_use(self):
        self.use(self.org_a, 'openai')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.use(self.org_a, 'claude')

    def test_workers_and_requests_read_the_same_database(self):
        from apps.infra.db_router import OrgRegionalRouter
        router = OrgRegionalRouter()
        self.assertEqual(router.db_for_read(AIProviderConfig), 'default')
        self.assertFalse(router.allow_migrate('eu_cluster', 'ai', model_name='aiproviderconfig'))


class HealthTest(Base):
    def test_a_failing_provider_trips_only_its_own_breaker(self):
        self.use(self.org_a, 'openai')
        self.use(self.org_b, 'openai', KEY_B)
        self.net.on('api.openai.com', TimeoutError())
        with override_settings(AI_BREAKER_FAILURES=2):
            for _ in range(3):
                with self.assertRaises(llm.LLMUnavailable):
                    llm.complete_text('x', organization=self.org_a)
            self.assertEqual(len(self.net.calls), 2)                  # the third did not wait for a timeout
            self.net.on('api.openai.com', openai_reply('fine'))
            self.assertEqual(llm.complete_text('x', organization=self.org_b).text, 'fine')
            self.assertFalse(llm.breaker_open('openai'))

    def test_a_bad_key_is_shown_and_the_owner_told_once(self):
        c = self.use(self.org_a, 'openai')
        self.net.on('api.openai.com', (401, {}))
        for _ in range(2):
            with self.assertRaises(llm.LLMUnavailable):
                llm.complete_text('x', organization=self.org_a)
        c.refresh_from_db()
        self.assertEqual((c.status, c.last_error_code, c.is_active), ('failed', 'auth', True))
        note = Notification.objects.get(event='ai.provider_failed')
        self.assertEqual((note.user_id, note.path), (self.user_a.pk, f'/w/{self.org_a.pk}/settings/ai-provider'))
        self.net.on('api.openai.com', openai_reply())
        llm.complete_text('x', organization=self.org_a)
        c.refresh_from_db()
        self.assertEqual((c.status, c.last_error_code), ('connected', ''))

    def test_server_errors_are_retried_once(self):
        self.use(self.org_a, 'openai')
        self.net.on('api.openai.com', (503, {}), openai_reply('second try'))
        self.assertEqual(llm.complete_text('x', organization=self.org_a).text, 'second try')


class AdapterTest(Base):
    HISTORY = [{'role': 'assistant', 'text': 'Welcome'}, {'role': 'user', 'text': 'find a flat'}]
    TOOLS = [{'name': 'search', 'description': 'd', 'parameters': {'type': 'object', 'properties': {}}}]

    def backend(self, provider, **kw):
        return P.build(AIProviderConfig(provider=provider, api_key=kw.pop('key', KEY_A), model=kw.pop('model', 'm-1'), **kw))

    def after_tool(self, provider, step):
        return self.HISTORY + [
            {'role': 'assistant', 'text': step.text, 'tool_calls': step.tool_calls, 'raw': step.raw, 'provider': provider},
            {'role': 'tool', 'id': step.tool_calls[0].id, 'name': 'search', 'result': {'n': 2}}]

    def test_claude(self):
        content = [{'type': 'thinking', 'thinking': '', 'signature': 'sig'},
                   {'type': 'tool_use', 'id': 'tu1', 'name': 'search', 'input': {'x': 1}}]
        self.net.on('api.anthropic.com', {'content': content, 'stop_reason': 'tool_use',
                                          'usage': {'input_tokens': 5, 'output_tokens': 2, 'cache_read_input_tokens': 7}},
                    claude_reply('done'))
        b = self.backend('claude', options={'effort': 'low'})
        step = b.step('sys', self.HISTORY, self.TOOLS)
        self.assertEqual((step.tool_calls, step.prompt_tokens), ([ToolCall('tu1', 'search', {'x': 1})], 12))
        body = self.net.calls[0].json
        self.assertNotIn('temperature', body)                          # refused by the API version we send
        self.assertEqual(self.net.calls[0].headers['anthropic-version'], '2026-10-21')
        self.assertEqual((body['system'], body['output_config']), ('sys', {'effort': 'low'}))
        self.assertEqual([m['role'] for m in body['messages']], ['user', 'assistant', 'user'])
        self.assertEqual(body['tools'][0]['input_schema'], self.TOOLS[0]['parameters'])
        self.assertGreater(body['max_tokens'], 1024)                   # room for thinking
        b.step('sys', self.after_tool('claude', step), [])
        body = self.net.calls[1].json
        self.assertEqual(body['messages'][3]['content'], content)      # thinking goes back untouched
        self.assertEqual(body['messages'][4]['content'][0]['tool_use_id'], 'tu1')
        self.assertEqual((body['tools'][0]['name'], body['tool_choice']), ('search', {'type': 'none'}))
        b.analyze_image(b'img', 'image/png', 'what')
        self.assertEqual(self.net.calls[2].json['messages'][0]['content'][0]['source']['media_type'], 'image/png')

    def test_claude_refusal_is_an_error(self):
        self.net.on('api.anthropic.com', claude_reply('', stop_reason='refusal'))
        with self.assertRaises(E.ProviderError) as ctx:
            self.backend('claude').complete('x')
        self.assertEqual(ctx.exception.code, 'refused')

    def test_openai_learns_what_a_model_accepts(self):
        self.net.on('api.openai.com', (400, {'error': {'param': 'temperature', 'message': "Unsupported value: 'temperature'"}}),
                    openai_reply('fine'))
        b = self.backend('openai')
        self.assertEqual(b.complete('x', json_mode=True).text, 'fine')
        first, second = (c.json for c in self.net.calls)
        self.assertIn('max_completion_tokens', first)
        self.assertEqual(first['response_format'], {'type': 'json_object'})
        self.assertIn('temperature', first)
        self.assertNotIn('temperature', second)
        self.backend('openai').complete('y')                           # remembered by the next instance
        self.assertNotIn('temperature', self.net.calls[2].json)

    def test_openai_tools_audio_and_vectors(self):
        self.net.on('api.openai.com', openai_reply('', tool='search'), openai_reply('done'))
        b = self.backend('openai')
        step = b.step('sys', self.HISTORY, self.TOOLS)
        self.assertEqual(step.tool_calls, [ToolCall('t1', 'search', {'x': 1})])
        b.step('sys', self.after_tool('openai', step), [])
        sent = self.net.calls[1].json['messages']
        self.assertEqual((sent[3]['tool_calls'][0]['id'], sent[4]['role'], sent[4]['tool_call_id']), ('t1', 'tool', 't1'))
        self.net.on('api.openai.com', {'text': ' salam '})
        self.assertEqual(b.transcribe_audio(b'ogg', 'audio/ogg; codecs=opus'), 'salam')
        self.assertEqual(self.net.calls[-1].files['file'][0], 'voice.ogg')
        self.net.on('api.openai.com', {'data': [{'index': 1, 'embedding': [2]}, {'index': 0, 'embedding': [1]}]})
        self.assertEqual(b.embed(['a', 'b']), [[1], [2]])
        self.assertEqual(self.net.calls[-1].json['dimensions'], 768)

    def test_deepseek_gets_its_reasoning_back_and_reads_no_images(self):
        self.net.on('api.deepseek.com', openai_reply('', tool='search', reasoning_content='because'), openai_reply('done'))
        b = self.backend('deepseek')
        step = b.step('', self.HISTORY, self.TOOLS)
        b.step('', self.after_tool('deepseek', step), self.TOOLS)
        self.assertEqual(self.net.calls[1].json['messages'][2]['reasoning_content'], 'because')
        with self.assertRaises(E.ProviderError) as ctx:
            b.analyze_image(b'x', 'image/png', 'p')
        self.assertEqual(ctx.exception.code, 'unsupported')

    def test_local_formats(self):
        self.net.on('ai.example.com', openai_reply('hi'))
        self.assertEqual(self.backend('local', base_url='https://ai.example.com').complete('x').text, 'hi')
        self.assertEqual(self.net.calls[-1].url, 'https://ai.example.com/v1/chat/completions')
        self.net.on('ai.example.com', {'message': {'content': '', 'tool_calls': [
            {'function': {'name': 'search', 'arguments': {'x': 1}}}]}, 'prompt_eval_count': 3, 'eval_count': 1},
            {'message': {'content': 'done'}})
        b = self.backend('local', base_url='https://ai.example.com', key='', options={'api_format': 'ollama'})
        step = b.step('sys', self.HISTORY, self.TOOLS)
        self.assertEqual((self.net.calls[-1].url, self.net.calls[-1].headers), ('https://ai.example.com/api/chat', {}))
        self.assertEqual((step.tool_calls, step.prompt_tokens), ([ToolCall('call_0', 'search', {'x': 1})], 3))
        self.assertEqual(b.step('sys', self.after_tool('local', step), self.TOOLS).text, 'done')
        rows = self.net.calls[-1].json['messages']
        self.assertEqual((rows[3]['tool_calls'][0]['function']['arguments'], rows[4]['tool_name']), ({'x': 1}, 'search'))

    def test_gemini_uses_the_organizations_key_and_model(self):
        with patch('google.genai.Client') as client:
            client.return_value.models.generate_content.return_value = SimpleNamespace(text='gem', usage_metadata=None)
            b = self.backend('gemini', key='AIza-own', model='gemini-x')
            self.assertEqual(b.complete('x').text, 'gem')
            b.analyze_image(b'img', 'image/png', 'what')               # was a TypeError with the current SDK
            b.transcribe_audio(b'ogg', 'audio/ogg')
        self.assertEqual(client.call_args.kwargs['api_key'], 'AIza-own')
        used = {c.kwargs['model'] for c in client.return_value.models.generate_content.call_args_list}
        self.assertEqual(used, {'gemini-x'})

    def test_gemini_without_a_key_never_takes_the_platforms(self):
        with override_settings(GEMINI_API_KEY='platform-key'), self.assertRaises(E.ProviderError):
            self.backend('gemini', key='')

    def test_error_codes(self):
        for status, body, code in ((401, '', 'auth'), (400, 'API key not valid', 'auth'), (402, '', 'quota'),
                                   (400, 'Your credit balance is too low', 'quota'), (429, 'insufficient_quota', 'quota'),
                                   (429, '', 'rate_limited'), (404, '', 'model_not_found'), (403, '', 'permission'),
                                   (302, '', 'redirected'), (529, '', 'provider_error'), (400, 'x', 'bad_request')):
            self.assertEqual(E.from_status(status, body).code, code, (status, body))
        self.assertEqual(str(E.from_status(400, f'bad {KEY_A}')), 'bad_request')

    def test_a_full_tool_turn_through_the_router(self):
        self.use(self.org_a, 'openai')
        self.net.on('api.openai.com', openai_reply('', tool='lookup'), openai_reply('All done.'))
        seen = []

        def lookup(x: int) -> dict:
            """Look something up."""
            seen.append(x)
            return {'answer': 'ok'}
        result = llm.chat('hi', [], [ToolSpec.from_callable(lookup)], 'sys', organization=self.org_a)
        self.assertEqual((seen, result.provider, result.own, result.steps), ([1], 'openai', True, 2))


class SettingsApiTest(Base):
    def put(self, provider='openai', user=None, **body):
        body = {'api_key': KEY_A, 'model': 'gpt-x', **body}
        return self.api(user or self.user_a).put(f'{V1}{provider}/', body, format='json')

    def test_empty_list(self):
        r = self.api(self.user_a).get(V1)
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.data['active'])
        self.assertEqual([(x['provider'], x['state']) for x in r.data['results']],
                         [(p, 'not_configured') for p in ('local', 'gemini', 'claude', 'openai', 'deepseek')])

    def test_saving_is_not_connecting(self):
        r = self.put()
        self.assertEqual(r.status_code, 200, r.data)
        row = next(x for x in r.data['results'] if x['provider'] == 'openai')
        self.assertEqual((row['state'], row['has_api_key'], row['key_hint'], r.data['active']),
                         ('untested', True, 'AAA1', None))
        self.assertEqual(self.net.calls, [])
        self.assertNotIn(KEY_A, r.content.decode())
        with connection.cursor() as cur:
            cur.execute('SELECT api_key FROM ai_provider_configs')
            self.assertTrue(cur.fetchone()[0].startswith('enc1:'))

    def test_activation_needs_a_passed_test(self):
        self.net.on('api.openai.com', (401, {'error': KEY_A}))
        r = self.put(activate=True)
        self.assertEqual((r.status_code, r.data['error_info']['code']), (409, 'ai_provider.auth'))
        self.assertNotIn(KEY_A, r.content.decode())
        self.assertFalse(AIProviderConfig.objects.exists())
        self.net.on('api.openai.com', openai_reply())
        r = self.put(activate=True)
        self.assertEqual(r.data['active'], 'openai')
        self.assertIn('tools', self.net.calls[-1].json)                # the assistant needs tool calling
        self.assertEqual(AuditEvent.objects.filter(action='ai.provider_activated', organization_id=str(self.org_a.pk)).count(), 1)
        self.assertNotIn(KEY_A, str(list(AuditEvent.objects.values('meta', 'personal'))))

    def test_a_model_without_tools_is_refused(self):
        self.net.on('api.openai.com', (400, {'error': 'x'}), openai_reply())
        self.assertEqual(self.put(activate=True).data['error_info']['code'], 'ai_provider.tools_unsupported')

    def test_a_bad_change_does_not_break_the_provider_in_use(self):
        self.use(self.org_a, 'openai', model='good')
        self.net.on('api.openai.com', (404, {}))
        r = self.put(api_key='', model='typo')
        self.assertEqual(r.data['error_info']['code'], 'ai_provider.model_not_found')
        c = AIProviderConfig.objects.get()
        self.assertEqual((c.model, c.is_active, c.api_key), ('good', True, KEY_A))

    def test_switching_keeps_the_other_settings_and_the_other_organization(self):
        self.use(self.org_a, 'openai')
        other = self.use(self.org_b, 'openai', KEY_B)
        r = self.put('claude', api_key=KEY_B, activate=True)
        self.assertEqual(r.data['active'], 'claude')
        self.assertEqual(AIProviderConfig.objects.get(organization=self.org_a, provider='openai').api_key, KEY_A)
        before = other.updated_at
        other.refresh_from_db()
        self.assertEqual((other.is_active, other.updated_at), (True, before))
        r = self.api(self.user_a).post(f'{V1}use-platform/')
        self.assertIsNone(r.data['active'])
        self.assertIsNone(P.active(self.org_a))
        self.assertIsNotNone(P.active(self.org_b))

    def test_test_endpoint(self):
        api = self.api(self.user_a)
        r = api.post(f'{V1}openai/test/', {'api_key': KEY_A, 'model': 'gpt-x'}, format='json')
        self.assertEqual((r.status_code, r.data['ok']), (200, True))
        self.assertFalse(AIProviderConfig.objects.exists())            # a draft is not saved
        self.put()
        api.post(f'{V1}openai/test/', {'model': 'other'}, format='json')
        self.assertEqual(AIProviderConfig.objects.get().status, 'untested')      # another model was tested
        api.post(f'{V1}openai/test/', {}, format='json')
        c = AIProviderConfig.objects.get()
        self.assertEqual((c.status, c.last_success_at is not None), ('connected', True))
        self.net.on('api.openai.com', (429, {'error': 'insufficient_quota'}))
        r = api.post(f'{V1}openai/test/', {}, format='json')
        self.assertEqual((r.data['ok'], r.data['code']), (False, 'quota'))
        self.assertEqual(AIProviderConfig.objects.get().status, 'failed')

    def test_models_come_from_the_provider(self):
        self.net.on('api.anthropic.com', {'data': [{'id': 'claude-new', 'display_name': 'Claude New'}]})
        r = self.api(self.user_a).post(f'{V1}claude/models/', {'api_key': KEY_B}, format='json')
        self.assertEqual(r.data['results'], [{'id': 'claude-new', 'label': 'Claude New'}])
        self.net.on('api.anthropic.com', (401, {}))
        r = self.api(self.user_a).post(f'{V1}claude/models/', {'api_key': KEY_B}, format='json')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (409, 'ai_provider.auth'))

    def test_validation(self):
        api = self.api(self.user_a)
        for provider, body, field in (
                ('openai', {'model': 'm'}, 'api_key'), ('openai', {'api_key': KEY_A}, 'model'),
                ('openai', {'api_key': 'two words', 'model': 'm'}, 'api_key'),
                ('openai', {'api_key': KEY_A, 'model': 'bad model!'}, 'model'),
                ('local', {'model': 'm'}, 'base_url'), ('local', {'model': 'm', 'base_url': 'http://ai.example.com'}, 'base_url'),
                ('local', {'model': 'm', 'base_url': 'https://10.0.0.5/v1'}, 'base_url'),
                ('local', {'model': 'm', 'base_url': 'https://redis'}, 'base_url'),
                ('local', {'model': 'm', 'base_url': 'https://u:p@ai.example.com'}, 'base_url'),
                ('local', {'model': 'm', 'base_url': 'https://ai.example.com/?x=1'}, 'base_url'),
                ('claude', {'api_key': KEY_B, 'model': 'm', 'options': {'api_format': 'ollama'}}, 'options.api_format')):
            r = api.put(f'{V1}{provider}/', body, format='json')
            self.assertEqual(r.status_code, 400, body)
            self.assertIn(field, r.data['error_info']['fields'], body)
        self.assertEqual(api.put(f'{V1}mistral/', {}, format='json').status_code, 404)
        self.assertEqual(self.net.calls, [])

    def test_a_stored_key_is_never_sent_to_a_new_address(self):
        self.put('local', base_url='https://ai.example.com', api_key=KEY_A, model='m')
        api = self.api(self.user_a)
        for path in ('', 'test/', 'models/'):
            send = api.put if not path else api.post
            r = send(f'{V1}local/{path}', {'base_url': 'https://evil.example.net'}, format='json')
            self.assertEqual((r.status_code, 'api_key' in r.data['error_info']['fields']), (400, True), path)
        self.assertEqual(self.net.calls, [])
        r = api.put(f'{V1}local/', {'base_url': 'https://new.example.com', 'remove_api_key': True}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(AIProviderConfig.objects.get().api_key, '')

    def test_digits_in_a_key_survive_the_personal_data_filter(self):
        key = 'sk-4111111111111111-03001234567-35202-1234567-1'
        self.assertEqual(self.put(api_key=key, model='claude-20251001').status_code, 200)
        c = AIProviderConfig.objects.get()
        self.assertEqual((c.api_key, c.model), (key, 'claude-20251001'))

    def test_who_may_open_it(self):
        agent, _ = make_agent(org=self.org_a)
        for c in (self.api(agent), self.api(self.user_b, self.org_a)):
            for method, path in (('get', ''), ('put', 'openai/'), ('delete', 'openai/'), ('post', 'openai/test/'),
                                 ('post', 'openai/models/'), ('post', 'use-platform/')):
                self.assertEqual(getattr(c, method)(V1 + path, {}, format='json').status_code, 403, (method, path))
        self.assertIn(APIClient().get(V1).status_code, (401, 403))

    def test_an_organization_in_the_body_is_ignored(self):
        self.put(user=self.user_b, organization=str(self.org_a.pk), organization_id=str(self.org_a.pk))
        self.assertEqual(AIProviderConfig.objects.get().organization_id, self.org_b.pk)

    def test_delete(self):
        self.use(self.org_a, 'openai')
        api = self.api(self.user_a)
        self.assertEqual(api.delete(f'{V1}openai/').data['error_info']['code'], 'ai_provider.in_use')
        api.post(f'{V1}use-platform/')
        self.assertEqual(api.delete(f'{V1}openai/').status_code, 200)
        self.assertEqual(api.delete(f'{V1}openai/').status_code, 404)

    def test_usage_counts_own_calls_only(self):
        self.use(self.org_a, 'openai')
        llm.complete_text('x', organization=self.org_a)
        AIInteraction.objects.create(organization=self.org_a, interaction_type='ocr', provider='openai', prompt_tokens=99)
        r = self.api(self.user_a).get(V1)
        row = next(x for x in r.data['results'] if x['provider'] == 'openai')
        self.assertEqual(row['usage'], {'calls': 1, 'tokens_in': 10, 'tokens_out': 4})

    def test_changes_are_rate_limited(self):
        from apps.core.throttles import AIProviderThrottle
        with patch.object(AIProviderThrottle, 'get_rate', return_value='2/hour'):
            codes = [self.api(self.user_a).post(f'{V1}openai/test/', {'api_key': KEY_A, 'model': 'm'}, format='json').status_code
                     for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


class AddressTest(SimpleTestCase):
    @contextmanager
    def server(self, status=200, body=b'{"data": []}', location=None):
        hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((self.path, self.headers.get('Authorization')))
                self.send_response(status)
                if location:
                    self.send_header('Location', location)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        httpd = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            yield f'localhost:{httpd.server_port}', hits
        finally:
            httpd.shutdown()
            httpd.server_close()

    def models(self, host):
        return P.models_for(AIProviderConfig(provider='local', base_url=f'http://{host}/v1', api_key=KEY_A))

    def test_internal_addresses_get_nothing(self):
        with self.server() as (host, hits), self.assertRaises(E.ProviderError) as ctx:
            self.models(host)                                          # a name that resolves inside
        self.assertEqual((ctx.exception.code, hits), ('address_blocked', []))

    def test_the_operator_can_allow_one_host(self):
        with self.server() as (host, hits):
            with override_settings(AI_LOCAL_ALLOWED_HOSTS=[host]):
                self.assertEqual(self.models(host), [])
            with override_settings(AI_LOCAL_ALLOWED_HOSTS=['localhost:1']), self.assertRaises(E.ProviderError):
                self.models(host)
        self.assertEqual(hits, [('/v1/models', f'Bearer {KEY_A}')])

    def test_redirects_are_not_followed(self):
        with self.server() as (inside, inside_hits), self.server(302, b'', f'http://{inside}/') as (host, _):
            with override_settings(AI_LOCAL_ALLOWED_HOSTS=[host, inside]), self.assertRaises(E.ProviderError) as ctx:
                self.models(host)
        self.assertEqual((ctx.exception.code, inside_hits), ('redirected', []))

    def test_long_answers_are_cut_off(self):
        with self.server(body=b'x' * 5000) as (host, _), self.assertRaises(outbound.ResponseTooLarge):
            outbound.bounded('GET', f'http://{host}/', timeout=5, max_bytes=1000, guarded=False)

    def test_keys_are_masked_in_logs(self):
        from apps.core.log_filters import mask_personal
        for secret in (KEY_A, KEY_B, 'AIzaSyA1234567890abcdefghijk', 'Bearer abcdef1234567890xyz'):
            self.assertNotIn(secret.removeprefix('Bearer '), mask_personal(f'failed with {secret} today'))


class FeatureTest(Base):
    def voice(self, org):
        from apps.whatsapp.stt_services import STTService
        with patch.object(STTService, '_try_openai_whisper', return_value=None) as platform, \
                patch.object(STTService, '_try_gemini', return_value=None):
            return STTService.transcribe(b'ogg', 'audio/ogg', organization=org), platform.called

    def test_voice_notes(self):
        c = self.use(self.org_a, 'claude')
        self.assertEqual(self.voice(self.org_a)[1], False)             # no consent: nobody else hears it
        AIProviderConfig.objects.filter(pk=c.pk).update(platform_for_missing=True)
        self.assertEqual(self.voice(self.org_a)[1], True)
        self.use(self.org_b, 'openai')
        self.net.on('api.openai.com', {'text': 'salam'})
        result, platform = self.voice(self.org_b)
        self.assertEqual((result.text, result.provider, platform), ('salam', 'openai', False))
        self.net.on('api.openai.com', (500, {}))
        result, platform = self.voice(self.org_b)
        self.assertEqual((result.text, platform), ('', False))         # its own failure is no consent either

    def test_photos_and_documents(self):
        from apps.ai.agent import RealTronAgent
        self.use(self.org_a, 'deepseek')
        agent = RealTronAgent()
        self.assertIn("can't read photos", agent.chat_with_image('923001', b'x', 'image/png', organization=self.org_a))
        self.assertIn("can't read documents", agent.verify_document_image('923001', b'x', 'image/png', organization=self.org_a))
        self.use(self.org_b, 'claude')
        self.assertEqual(agent.chat_with_image('923001', b'x', 'image/png', organization=self.org_b), 'from claude')

    def chunk(self, org, n=0):
        return KnowledgeChunk.objects.create(market='PK', organization=org, source='faq', title='FAQ', position=n,
                                             content='Parking is free', content_sha256='x')

    def test_knowledge_vectors_stay_in_their_own_space(self):
        from apps.ai import knowledge_store as K
        self.use(self.org_a, 'openai')
        self.use(self.org_b, 'claude', platform_for_missing=False)
        mine, theirs, market = self.chunk(self.org_a), self.chunk(self.org_b), self.chunk(None)
        self.net.on('api.openai.com', {'data': [{'index': 0, 'embedding': [1.0] + [0.0] * 767}]})
        with patch.object(embeddings, '_call', side_effect=lambda t, _: [[1.0] + [0.0] * 767 for _x in t]) as platform:
            K.embed_pending()
            for c in (mine, theirs, market):
                c.refresh_from_db()
            self.assertEqual(mine.embedding_model, 'openai:text-embedding-3-small')
            self.assertIsNone(theirs.embedding)                        # no consent: not sent to the platform
            self.assertEqual(platform.call_count, 1)                   # the market's passage only
            hits, mode = K.retrieve('parking', market='PK', organization=self.org_b)
            self.assertEqual((mode, {h.chunk.pk for h in hits}), ('text', {theirs.pk, market.pk}))
            self.assertEqual(platform.call_count, 1)
            hits, mode = K.retrieve('parking', market='PK', organization=self.org_a)
            self.assertEqual((mode, {h.chunk.pk for h in hits}), ('hybrid', {mine.pk, market.pk}))
        AIProviderConfig.objects.filter(organization=self.org_b).update(platform_for_missing=True)
        self.assertEqual(embeddings.model_name(self.org_b), embeddings.model_name())

    def test_switching_makes_new_vectors_in_the_background(self):
        mine = self.chunk(self.org_a)
        vector = {'data': [{'index': 0, 'embedding': [1.0] + [0.0] * 767}]}
        self.net.on('api.openai.com', openai_reply(), vector)
        with self.captureOnCommitCallbacks(execute=True):
            P.save(self.org_a, 'openai', {'api_key': KEY_A, 'model': 'm'}, activate=True, actor=self.user_a)
        mine.refresh_from_db()
        self.assertEqual(mine.embedding_model, 'openai:text-embedding-3-small')

    def test_plan_limits_do_not_stop_an_own_key(self):
        from apps.ai.service import AIServiceManager
        from apps.ai.token_governor import BudgetStatus, SlidingWindowTokenBudget
        full = BudgetStatus(used=100, limit=100, percent=100.0, state='hard_limit')
        with patch.object(SlidingWindowTokenBudget, 'check_budget', return_value=full):
            self.assertIsNotNone(AIServiceManager._check_token_throttle(self.org_a, str(self.org_a.pk)))
            self.use(self.org_a, 'openai')
            self.assertIsNone(AIServiceManager._check_token_throttle(self.org_a, str(self.org_a.pk)))
            r = self.api(self.user_a).get('/api/v1/ai/token-budget/')
            self.assertFalse(r.data['enforced'])

    def test_a_whatsapp_turn_is_answered_by_the_organizations_provider(self):
        from apps.ai.models import AITrace
        from apps.ai.service import AIServiceManager
        from apps.ai.token_governor import SlidingWindowTokenBudget
        self.use(self.org_a, 'claude')
        self.net.on('api.anthropic.com', claude_reply('Tell me your budget, please.'))
        with patch.object(SlidingWindowTokenBudget, 'record_tokens') as counted:
            reply = AIServiceManager().process('923001112223', 'which area should my brother look at',
                                               organization=self.org_a)
        self.assertEqual(reply, 'Tell me your budget, please.')
        trace = AITrace.objects.get()
        self.assertEqual((trace.provider, trace.organization_id, trace.tokens_in), ('claude', self.org_a.pk, 9))
        counted.assert_not_called()
        self.assertEqual(AIInteraction.objects.get().own_provider, True)

    def test_web_features_pass_their_organization(self):
        self.use(self.org_a, 'openai')
        self.net.on('api.openai.com', openai_reply('{"risk": "low", "flags": []}'))
        r = self.api(self.user_a).post('/api/v1/verification/fraud-check/', {'query': 'is this plot file real'}, format='json')
        self.assertEqual((r.status_code, r.data['source'], self.net.hosts()), (200, 'ai', ['api.openai.com']), r.data)


    def test_investment_commentary_uses_the_callers_organization(self):
        from apps.config.models import SystemConfig
        self.use(self.org_a, 'claude')
        SystemConfig.objects.update_or_create(key='feature_investment_commentary', defaults={'value': 'true'})
        cache.clear()
        self.net.on('api.anthropic.com', claude_reply('{"paragraphs": []}'))
        self.api(self.user_a).post('/api/v1/investment/commentary/', {
            'price': 1_000_000, 'monthly_rent': 6_000, 'country': 'AE', 'currency': 'AED'}, format='json')
        self.assertEqual(self.net.hosts(), ['api.anthropic.com'])


class NoKeyInRepr(SimpleTestCase):
    def test_repr(self):
        c = AIProviderConfig(provider='openai', api_key=KEY_A, model='m')
        self.assertNotIn(KEY_A, f'{c} {c!r} {P.build(c)!r}')
