"""
What can go wrong with a provider call, as a stable code (ADR-115).

``str(error)`` is the code only. Provider bodies can echo the request or part of a key, so they are used to
choose the code and are never logged, stored or returned.
"""
from __future__ import annotations

# code → safe English text (the web app translates by code)
MESSAGES = {
    'auth': 'The provider did not accept the API key.',
    'permission': 'The API key is not allowed to use this model or endpoint.',
    'model_not_found': 'The provider does not know this model, or the address is wrong.',
    'rate_limited': 'The provider is limiting requests for this key. Try again in a minute.',
    'quota': 'The provider account has no credit or quota left.',
    'timeout': 'The provider did not answer in time.',
    'unreachable': 'The address could not be reached.',
    'address_blocked': 'This address is not on the public internet, so it cannot be used.',
    'redirected': 'The address redirects elsewhere. Enter the final address.',
    'bad_request': 'The provider refused the request. Check the model and settings.',
    'bad_response': 'The address answered, but not in the expected format. Check the address and API format.',
    'refused': 'The provider declined to answer this request.',
    'provider_error': 'The provider had an internal error. Try again later.',
    'tools_unsupported': 'The model answers, but it does not support tool calling, which the assistant needs.',
    'embedding_unusable': 'The embedding model did not return the 768 numbers per text that knowledge search needs.',
    'busy': 'Too many AI requests are running for your organization. Try again in a minute.',
    'unsupported': 'The selected provider does not support this feature.',
}

# The organization has to change something; waiting does not help.
NEEDS_ATTENTION = frozenset({'auth', 'permission', 'model_not_found', 'quota', 'address_blocked', 'redirected'})


class ProviderError(RuntimeError):
    def __init__(self, code: str, detail: str = ''):
        self.code = code if code in MESSAGES else 'provider_error'
        self.detail = detail[:500]              # for choosing a fallback parameter; never shown or logged
        super().__init__(self.code)

    @property
    def message(self) -> str:
        return MESSAGES[self.code]


def from_status(status: int, body: str) -> ProviderError:
    text = (body or '')[:2000].lower()
    if status == 401 or 'api_key_invalid' in text or 'api key not valid' in text:
        code = 'auth'
    elif status == 402 or 'insufficient_quota' in text or 'credit balance' in text or 'insufficient balance' in text:
        code = 'quota'
    elif status == 403:
        code = 'permission'
    elif status in (404, 405):
        code = 'model_not_found'
    elif status in (408, 504):
        code = 'timeout'
    elif status == 429:
        code = 'rate_limited'
    elif 300 <= status < 400:
        code = 'redirected'
    elif 400 <= status < 500:
        code = 'model_not_found' if 'model' in text and ('not exist' in text or 'not found' in text) else 'bad_request'
    else:
        code = 'provider_error'
    return ProviderError(code, text)


def classify(exc: Exception) -> ProviderError:
    """Any exception of a provider call (SDKs included) as a ``ProviderError``."""
    import requests

    from apps.core.outbound import BlockedAddress, ResponseTooLarge
    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, BlockedAddress):
        return ProviderError('address_blocked')
    if isinstance(exc, ResponseTooLarge):
        return ProviderError('bad_response')
    if isinstance(exc, (requests.Timeout, TimeoutError)) or 'timeout' in type(exc).__name__.lower():
        return ProviderError('timeout')
    if isinstance(exc, (requests.RequestException, ConnectionError)) or 'connect' in type(exc).__name__.lower():
        return ProviderError('unreachable')
    status = getattr(exc, 'code', None) or getattr(exc, 'status_code', None)      # google-genai, openai
    if isinstance(status, int):
        return from_status(status, str(getattr(exc, 'message', '') or ''))
    return ProviderError('provider_error')
