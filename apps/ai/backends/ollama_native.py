"""Ollama's own API (``/api/chat``) for an organization's local server (ADR-115)."""
from __future__ import annotations

import base64

from apps.ai.usage import record_usage

from .base import Completion, Step, ToolCall
from .chat_completions import ChatCompletionsBackend
from .errors import ProviderError


class OllamaNativeBackend(ChatCompletionsBackend):
    def _ask(self, model, messages, *, max_tokens, temperature=None, json_mode=False, tools=None, timeout=None):
        options = {'num_predict': max_tokens + self.headroom}
        if temperature is not None:
            options['temperature'] = temperature
        body = {'model': model, 'messages': messages, 'stream': False, 'options': options}
        if json_mode:
            body['format'] = 'json'
        if tools:
            body['tools'] = tools
        data = self._request('POST', '/api/chat', timeout, json=body)
        message = data.get('message')
        if not isinstance(message, dict):
            raise ProviderError('bad_response')
        tin, tout = data.get('prompt_eval_count'), data.get('eval_count')
        record_usage(model, tin, tout)
        return message, int(tin or 0), int(tout or 0)

    def complete(self, prompt, *, system='', max_tokens=512, temperature=0.2, json_mode=False, timeout=30.0):
        messages = ([{'role': 'system', 'content': system}] if system else []) + [{'role': 'user', 'content': prompt}]
        message, tin, tout = self._ask(self.model, messages, max_tokens=max_tokens, temperature=temperature,
                                       json_mode=json_mode, timeout=timeout)
        return Completion((message.get('content') or '').strip(), self.model, tin, tout)

    def step(self, system, messages, tools, *, max_tokens=1024, temperature=0.3, timeout=30.0) -> Step:
        rows = []
        for m, row in zip(([{'role': 'system'}] if system else []) + [m for m in messages if self._kept(m)],
                          self._messages(system, messages)):
            if m['role'] == 'tool':
                row = {'role': 'tool', 'tool_name': m['name'], 'content': row['content']}
            elif m.get('tool_calls'):
                row = {'role': 'assistant', 'content': row['content'], 'tool_calls': [
                    {'function': {'name': c.name, 'arguments': c.args if isinstance(c.args, dict) else {}}}
                    for c in m['tool_calls']]}
            rows.append(row)
        message, tin, tout = self._ask(self.model, rows, max_tokens=max_tokens, temperature=temperature,
                                       tools=[{'type': 'function', 'function': t} for t in tools], timeout=timeout)
        calls = [ToolCall(f'call_{n}', (tc.get('function') or {}).get('name') or '',
                          (tc.get('function') or {}).get('arguments') or {})
                 for n, tc in enumerate(message.get('tool_calls') or ())]
        return Step((message.get('content') or '').strip(), calls, self.model, tin, tout, raw=message)

    @staticmethod
    def _kept(m) -> bool:
        return m['role'] in ('tool', 'assistant') or bool(m.get('text'))

    def analyze_image(self, image_bytes, mime_type, prompt) -> str:
        if not self.vision_model:
            raise ProviderError('unsupported')
        message, _, _ = self._ask(self.vision_model, [{
            'role': 'user', 'content': prompt, 'images': [base64.b64encode(image_bytes).decode()]}], max_tokens=800)
        return (message.get('content') or '').strip()

    def transcribe_audio(self, audio_bytes, mime_type) -> str:
        raise ProviderError('unsupported')

    def embed(self, texts, *, query=False) -> list:
        if not self.embedding_model:
            raise ProviderError('unsupported')
        rows = self._request('POST', '/api/embed', json={'model': self.embedding_model, 'input': texts}).get('embeddings')
        if not isinstance(rows, list):
            raise ProviderError('bad_response')
        return rows

    def list_models(self) -> list[dict]:
        rows = self._request('GET', '/api/tags').get('models')
        return [{'id': str(r['name']), 'label': str(r['name'])} for r in rows or ()
                if isinstance(r, dict) and r.get('name')]
