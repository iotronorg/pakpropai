"""
Providers with an OpenAI-style API, configured by an organization (ADR-115): OpenAI, DeepSeek, and local
servers that speak it (vLLM, LM Studio, llama.cpp, LocalAI, Ollama's ``/v1``).

Models differ in the parameters they accept (``max_tokens`` or ``max_completion_tokens``, ``temperature``,
``response_format``). A parameter a model refuses is left out and the refusal remembered, so no list of
models is kept in code.
"""
from __future__ import annotations

import base64
import hashlib
import json

from django.conf import settings
from django.core.cache import cache

from apps.ai.usage import record_usage

from .base import AIBackend, Completion, Step, ToolCall
from .errors import ProviderError
from .wire import request

QUIRKS_S = 86_400
_EXTENSIONS = {'audio/ogg': 'ogg', 'audio/opus': 'ogg', 'audio/mpeg': 'mp3', 'audio/mp4': 'm4a', 'audio/wav': 'wav',
               'audio/aac': 'aac', 'audio/amr': 'amr'}


class ChatCompletionsBackend(AIBackend):
    def __init__(self, *, name: str, base_url: str, model: str, api_key: str = '', vision_model: str = '',
                 embedding_model: str = '', transcription_model: str = '', timeout: float | None = None,
                 allow_listed: bool = False, send_dimensions: bool = False,
                 headroom: int | None = None):
        self.headroom = settings.AI_REASONING_HEADROOM if headroom is None else headroom
        self.name, self.model, self._key = name, model, api_key
        self.base_url = base_url.rstrip('/')
        self.vision_model, self.embedding_model = vision_model, embedding_model
        self.transcription_model = transcription_model
        self._timeout, self._allow_listed, self._send_dimensions = timeout, allow_listed, send_dimensions

    # ── Transport ─────────────────────────────────────────────────────────────

    def _headers(self) -> dict:
        return {'Authorization': f'Bearer {self._key}'} if self._key else {}

    def _request(self, method, path, timeout=None, **kwargs) -> dict:
        return request(method, f'{self.base_url}{path}', headers=self._headers(),
                       timeout=self._timeout or timeout or settings.AI_TIMEOUT_S, allow_listed=self._allow_listed,
                       **kwargs)

    def _quirks_key(self, model) -> str:
        return 'ai:quirks:' + hashlib.sha256(f'{self.base_url}|{model}'.encode()).hexdigest()

    def _chat(self, model, messages, *, max_tokens, temperature=None, json_mode=False, tools=None, timeout=None):
        key = self._quirks_key(model)
        # OpenAI's newer models only take max_completion_tokens; other servers mostly know the older name.
        quirks = set(cache.get(key) or ({'new_limit'} if self.name == 'openai' else ()))
        known = set(quirks)
        for _ in range(4):
            body = {'model': model, 'messages': messages}
            # Reasoning counts against the limit: leave room for it, or the visible answer comes back empty.
            limit = max_tokens + self.headroom
            body['max_completion_tokens' if 'new_limit' in quirks else 'max_tokens'] = limit
            if temperature is not None and 'no_temperature' not in quirks:
                body['temperature'] = temperature
            if json_mode and 'no_json' not in quirks:
                body['response_format'] = {'type': 'json_object'}
            if tools:
                body['tools'] = tools
            try:
                data = self._request('POST', '/chat/completions', timeout, json=body)
            except ProviderError as exc:
                learned = self._learn(exc, body, quirks)
                if learned is None:
                    raise
                quirks = learned
                continue
            if quirks != known:
                cache.set(key, sorted(quirks), QUIRKS_S)
            return self._message(model, data)
        raise ProviderError('bad_request')

    @staticmethod
    def _learn(exc, body, quirks):
        """The quirks after a refused parameter, or None when the refusal is about something else."""
        if exc.code != 'bad_request':
            return None
        if 'max_completion_tokens' in exc.detail and 'max_tokens' in body:
            return quirks | {'new_limit'}
        if 'max_completion_tokens' in body and 'max_completion_tokens' in exc.detail:
            return quirks - {'new_limit'}
        if 'temperature' in exc.detail and 'temperature' in body:
            return quirks | {'no_temperature'}
        if 'response_format' in exc.detail and 'response_format' in body:
            return quirks | {'no_json'}
        return None

    def _message(self, model, data):
        usage = data.get('usage') if isinstance(data.get('usage'), dict) else {}
        tokens_in, tokens_out = usage.get('prompt_tokens'), usage.get('completion_tokens')
        details = usage.get('prompt_tokens_details') if isinstance(usage.get('prompt_tokens_details'), dict) else {}
        cached = details.get('cached_tokens') or usage.get('prompt_cache_hit_tokens') or 0      # OpenAI, DeepSeek
        record_usage(model, tokens_in, tokens_out, cached)
        try:
            message = data['choices'][0]['message']
            if not isinstance(message, dict):
                raise TypeError
        except (KeyError, IndexError, TypeError):
            raise ProviderError('bad_response') from None
        if message.get('refusal') and not message.get('content'):
            raise ProviderError('refused')
        return message, int(tokens_in or 0), int(tokens_out or 0)

    # ── AIBackend ─────────────────────────────────────────────────────────────

    def complete(self, prompt, *, system='', max_tokens=512, temperature=0.2, json_mode=False, timeout=30.0):
        messages = ([{'role': 'system', 'content': system}] if system else []) + [{'role': 'user', 'content': prompt}]
        message, tin, tout = self._chat(self.model, messages, max_tokens=max_tokens, temperature=temperature,
                                        json_mode=json_mode, timeout=timeout)
        return Completion((message.get('content') or '').strip(), self.model, tin, tout)

    def step(self, system, messages, tools, *, max_tokens=1024, temperature=0.3, timeout=30.0) -> Step:
        message, tin, tout = self._chat(
            self.model, self._messages(system, messages), max_tokens=max_tokens, temperature=temperature,
            tools=[{'type': 'function', 'function': t} for t in tools], timeout=timeout)
        calls = []
        for n, tc in enumerate(message.get('tool_calls') or ()):
            fn = tc.get('function') or {}
            args = fn.get('arguments')
            if isinstance(args, str):
                try:
                    args = json.loads(args or '{}')
                except json.JSONDecodeError:
                    pass                                   # the runtime reports it as invalid
            calls.append(ToolCall(tc.get('id') or f'call_{n}', fn.get('name') or '', {} if args is None else args))
        return Step((message.get('content') or '').strip(), calls, self.model, tin, tout, raw=message)

    def _messages(self, system, messages):
        out = [{'role': 'system', 'content': system}] if system else []
        for m in messages:
            if m['role'] == 'tool':
                out.append({'role': 'tool', 'tool_call_id': m['id'],
                            'content': json.dumps(m['result'], ensure_ascii=False, default=str)})
            elif m['role'] == 'assistant':
                item = {'role': 'assistant', 'content': m.get('text') or ''}
                if m.get('tool_calls'):
                    item['tool_calls'] = [{'id': c.id, 'type': 'function', 'function': {
                        'name': c.name, 'arguments': c.args if isinstance(c.args, str) else json.dumps(c.args, default=str)}}
                        for c in m['tool_calls']]
                raw = m.get('raw') if m.get('provider') == self.name else None
                if isinstance(raw, dict) and raw.get('reasoning_content'):
                    item['reasoning_content'] = raw['reasoning_content']   # DeepSeek wants it back in a tool loop
                out.append(item)
            elif m.get('text'):
                out.append({'role': 'user', 'content': m['text']})
        return out

    def analyze_image(self, image_bytes, mime_type, prompt) -> str:
        if not self.vision_model:
            raise ProviderError('unsupported')
        data = base64.b64encode(image_bytes).decode()
        message, _, _ = self._chat(self.vision_model, [{'role': 'user', 'content': [
            {'type': 'text', 'text': prompt},
            {'type': 'image_url', 'image_url': {'url': f'data:{mime_type};base64,{data}'}}]}], max_tokens=800)
        return (message.get('content') or '').strip()

    def transcribe_audio(self, audio_bytes, mime_type) -> str:
        if not self.transcription_model:
            raise ProviderError('unsupported')
        base_type = (mime_type or '').split(';')[0].strip()
        data = self._request('POST', '/audio/transcriptions', data={'model': self.transcription_model},
                             files={'file': (f'voice.{_EXTENSIONS.get(base_type, "ogg")}', audio_bytes, base_type)})
        return str(data.get('text') or '').strip()

    def embed(self, texts, *, query=False) -> list:
        if not self.embedding_model:
            raise ProviderError('unsupported')
        body = {'model': self.embedding_model, 'input': texts}
        if self._send_dimensions:
            body['dimensions'] = settings.KNOWLEDGE_EMBED_DIM
        data = self._request('POST', '/embeddings', json=body)
        try:
            return [row['embedding'] for row in sorted(data['data'], key=lambda r: r.get('index', 0))]
        except (KeyError, TypeError, AttributeError):
            raise ProviderError('bad_response') from None

    def list_models(self) -> list[dict]:
        rows = self._request('GET', '/models').get('data')
        return [{'id': str(r['id']), 'label': str(r['id'])} for r in rows or () if isinstance(r, dict) and r.get('id')]

    @property
    def label(self) -> str:
        return f'{self.name}:{self.model}'
