"""
Anthropic Claude (Messages API, version 2026-10-21), configured by an organization (ADR-115).

* This API version takes no sampling parameters, so ``temperature`` is not sent.
* Thinking counts against ``max_tokens``: ``AI_REASONING_HEADROOM`` is added to the callers' small limits.
* An assistant turn is sent back exactly as received within a tool loop (thinking blocks must not be changed).
"""
from __future__ import annotations

import base64
import json

from django.conf import settings

from apps.ai.usage import record_usage

from .base import AIBackend, Completion, Step, ToolCall
from .errors import ProviderError
from .wire import request

BASE_URL = 'https://api.anthropic.com/v1'
API_VERSION = '2026-10-21'
JSON_ONLY = 'Reply with one JSON value only: no Markdown, no code fence and no text around it.'


class ClaudeBackend(AIBackend):
    name = 'claude'

    def __init__(self, *, api_key: str, model: str, effort: str = ''):
        self._key, self.model, self._effort = api_key, model, effort

    def _request(self, method, path, timeout=None, **kwargs) -> dict:
        return request(method, f'{BASE_URL}{path}', timeout=timeout or settings.AI_TIMEOUT_S, headers={
            'x-api-key': self._key, 'anthropic-version': API_VERSION}, **kwargs)

    def _send(self, messages, *, system='', max_tokens=1024, tools=None, no_tools=False, timeout=None):
        body = {'model': self.model, 'max_tokens': max_tokens + settings.AI_REASONING_HEADROOM, 'messages': messages}
        if system:
            body['system'] = system
        if tools:
            body['tools'] = tools
            if no_tools:
                body['tool_choice'] = {'type': 'none'}
        if self._effort:
            body['output_config'] = {'effort': self._effort}
        data = self._request('POST', '/messages', timeout, json=body)
        usage = data.get('usage') if isinstance(data.get('usage'), dict) else {}
        cached = int(usage.get('cache_read_input_tokens') or 0)
        tokens_in = usage.get('input_tokens')
        if tokens_in is not None:                # the API reports cached input separately
            tokens_in = int(tokens_in) + cached + int(usage.get('cache_creation_input_tokens') or 0)
        record_usage(self.model, tokens_in, usage.get('output_tokens'), cached)
        content = data.get('content')
        if not isinstance(content, list):
            raise ProviderError('bad_response')
        if data.get('stop_reason') == 'refusal':
            raise ProviderError('refused')
        text = ''.join(b.get('text') or '' for b in content if b.get('type') == 'text').strip()
        return content, text, int(tokens_in or 0), int(usage.get('output_tokens') or 0)

    def complete(self, prompt, *, system='', max_tokens=512, temperature=0.2, json_mode=False, timeout=30.0):
        if json_mode:
            system = f'{system}\n\n{JSON_ONLY}'.strip()
        _, text, tin, tout = self._send([{'role': 'user', 'content': prompt}], system=system, max_tokens=max_tokens,
                                        timeout=timeout)
        return Completion(text, self.model, tin, tout)

    def step(self, system, messages, tools, *, max_tokens=1024, temperature=0.3, timeout=30.0) -> Step:
        specs = [{'name': t['name'], 'description': t['description'], 'input_schema': t['parameters']} for t in tools]
        no_tools = False
        if not specs:                            # earlier tool calls in the conversation still need their definitions
            used = sorted({c.name for m in messages for c in m.get('tool_calls') or ()})
            specs = [{'name': n, 'description': 'Not available now.', 'input_schema': {'type': 'object'}} for n in used]
            no_tools = bool(specs)
        content, text, tin, tout = self._send(self._messages(messages), system=system, max_tokens=max_tokens,
                                              tools=specs, no_tools=no_tools, timeout=timeout)
        calls = [ToolCall(b.get('id') or '', b.get('name') or '', b.get('input') or {})
                 for b in content if b.get('type') == 'tool_use']
        return Step(text, calls, self.model, tin, tout, raw=content)

    @staticmethod
    def _messages(messages):
        out = []

        def add(role, content):
            if out and out[-1]['role'] == role == 'user':        # all results of one turn go in one message
                out[-1]['content'] += content
            else:
                out.append({'role': role, 'content': content})
        for m in messages:
            if m['role'] == 'tool':
                add('user', [{'type': 'tool_result', 'tool_use_id': m['id'],
                              'content': json.dumps(m['result'], ensure_ascii=False, default=str)}])
            elif m['role'] == 'assistant':
                if m.get('raw') and m.get('provider') == 'claude':
                    out.append({'role': 'assistant', 'content': m['raw']})
                    continue
                blocks = [{'type': 'text', 'text': m['text']}] if (m.get('text') or '').strip() else []
                blocks += [{'type': 'tool_use', 'id': c.id, 'name': c.name,
                            'input': c.args if isinstance(c.args, dict) else {}} for c in m.get('tool_calls') or ()]
                if blocks:
                    if not out:                  # the history window can start with the assistant's message
                        add('user', [{'type': 'text', 'text': '(Earlier messages are not shown.)'}])
                    out.append({'role': 'assistant', 'content': blocks})
            elif (m.get('text') or '').strip():
                add('user', [{'type': 'text', 'text': m['text']}])
        return out

    def analyze_image(self, image_bytes, mime_type, prompt) -> str:
        source = {'type': 'base64', 'media_type': (mime_type or 'image/jpeg').split(';')[0].strip(),
                  'data': base64.b64encode(image_bytes).decode()}
        kind = 'document' if source['media_type'] == 'application/pdf' else 'image'
        return self._send([{'role': 'user', 'content': [{'type': kind, 'source': source},
                                                        {'type': 'text', 'text': prompt}]}], max_tokens=800)[1]

    def transcribe_audio(self, audio_bytes, mime_type) -> str:
        raise ProviderError('unsupported')

    def list_models(self) -> list[dict]:
        rows = self._request('GET', '/models', params={'limit': 1000}).get('data')
        return [{'id': str(r['id']), 'label': str(r.get('display_name') or r['id'])}
                for r in rows or () if isinstance(r, dict) and r.get('id')]

    @property
    def label(self) -> str:
        return f'claude:{self.model}'
