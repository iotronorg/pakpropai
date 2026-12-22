"""
Which AI answers for an organization (ADR-115).

``active(organization)`` is the one lookup: the provider the organization switched on, or None for the
platform's AI. ``apps.ai.llm``, speech to text and embeddings ask it on every call, so a change applies to the
next call everywhere, workers included. The organization is the one passed, else the one of the surrounding
turn (``kill_switch.scope``).

Rules
* An organization with its own provider never falls back to the platform's (or any other) provider.
* A missing ability is an explicit :class:`~apps.ai.llm.FeatureUnsupported`. Voice notes and knowledge vectors
  may use the platform's AI only when the organization allowed it (``platform_for_missing``).
* ``PLATFORM_CHECKS`` judge the organization's own content, so they always run on the platform's AI.
* If the choice cannot be read, the call fails; it does not go to the platform.

Adding a provider: an adapter in ``backends/``, a ``CATALOGUE`` entry, a branch in ``build`` and a
``Provider`` choice (migration).
"""
from __future__ import annotations

import logging
import re
import threading
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from .backends.errors import MESSAGES, NEEDS_ATTENTION, ProviderError, classify

logger = logging.getLogger(__name__)

# Owner decision 2026-12-19: an organization does not choose who grades its own listings and documents.
PLATFORM_CHECKS = frozenset({'image.review', 'property.score', 'document.ocr'})

OPENAI_URL, DEEPSEEK_URL = 'https://api.openai.com/v1', 'https://api.deepseek.com'
EFFORTS = ('low', 'medium', 'high')
_MODEL = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,119}$')


@dataclass(frozen=True)
class Spec:
    key: str                 # api_key: required | optional
    url: str                 # base_url: required | optional | none
    options: tuple = ()      # accepted ``options``
    vision: bool = True
    transcription: bool = False
    embeddings: bool = False


CATALOGUE: dict[str, Spec] = {
    'local':    Spec('optional', 'required', ('api_format', 'vision_model', 'transcription_model', 'embedding_model',
                                              'timeout_s'), vision=False),
    'gemini':   Spec('required', 'none', transcription=True, embeddings=True),
    'claude':   Spec('required', 'none', ('effort',)),
    'openai':   Spec('required', 'optional', ('transcription_model', 'embedding_model'), transcription=True,
                     embeddings=True),
    'deepseek': Spec('required', 'none', vision=False),
}


class ConfigInvalid(ValueError):
    """``errors``: {field: (code, message)}."""

    def __init__(self, errors: dict):
        self.errors = errors
        super().__init__('; '.join(m for _, m in errors.values()))


# ── Resolution ────────────────────────────────────────────────────────────────

def active(organization=None):
    """The organization's own provider in use, or None: the platform's AI."""
    from . import kill_switch
    from .models import AIProviderConfig
    if organization is None:
        organization = kill_switch.current_organization()
    pk = getattr(organization, 'pk', None)
    if pk is None:
        return None
    return AIProviderConfig.objects.filter(organization_id=pk, is_active=True).first()


def for_prompt(prompt_name: str, organization=None):
    return None if prompt_name in PLATFORM_CHECKS else active(organization)


def build(config):
    """The adapter for a (saved or draft) configuration. The key lives only inside it."""
    from .backends.chat_completions import ChatCompletionsBackend
    from .backends.claude import ClaudeBackend
    from .backends.gemini import GeminiBackend
    from .backends.ollama_native import OllamaNativeBackend
    o = config.options or {}
    if config.provider == 'gemini':
        if not config.api_key:                    # never the platform's key by accident
            raise ProviderError('auth')
        return GeminiBackend(api_key=config.api_key, model=config.model)
    if config.provider == 'claude':
        return ClaudeBackend(api_key=config.api_key, model=config.model, effort=o.get('effort', ''))
    if config.provider == 'openai':
        return ChatCompletionsBackend(
            name='openai', base_url=config.base_url or OPENAI_URL, model=config.model, api_key=config.api_key,
            vision_model=config.model, send_dimensions=True,
            transcription_model=o.get('transcription_model') or settings.AI_ORG_OPENAI_TRANSCRIPTION_MODEL,
            embedding_model=o.get('embedding_model') or settings.AI_ORG_OPENAI_EMBEDDING_MODEL)
    if config.provider == 'deepseek':
        return ChatCompletionsBackend(name='deepseek', base_url=DEEPSEEK_URL, model=config.model,
                                      api_key=config.api_key)
    if config.provider == 'local':
        native = o.get('api_format') == 'ollama'
        base = config.base_url.rstrip('/')
        if not native and not urlsplit(base).path:
            base += '/v1'
        return (OllamaNativeBackend if native else ChatCompletionsBackend)(
            name='local', base_url=base, model=config.model, api_key=config.api_key, allow_listed=True,
            vision_model=o.get('vision_model', ''), embedding_model=o.get('embedding_model', ''),
            transcription_model=o.get('transcription_model', ''), timeout=o.get('timeout_s'),
            headroom=min(settings.AI_REASONING_HEADROOM, 1024))     # small context windows
    raise ProviderError('unsupported')


def capabilities(config) -> dict:
    """What works with this configuration: True or False per ability."""
    spec, o = CATALOGUE[config.provider], config.options or {}
    local_audio = config.provider == 'local' and o.get('api_format') != 'ollama' and bool(o.get('transcription_model'))
    return {'chat': True, 'tools': True, 'json': True,
            'vision': spec.vision or bool(o.get('vision_model')),
            'transcription': spec.transcription or local_audio,
            'embeddings': spec.embeddings or bool(o.get('embedding_model'))}


# ── Room for everyone else (QA-BE-045) ─────────────────────────────────────────

_slots_lock, _slots, _held = threading.Lock(), Counter(), threading.local()


@contextmanager
def room(config):
    """
    Around every operation on an organization's provider. How long it takes is up to a server the customer
    chose, and a web process has few threads, so in web processes at most ``AI_OWN_WEB_CALLS`` run at once
    (``AI_OWN_WEB_CALLS_PER_ORG`` of one organization); more are refused with ``busy``. The whole operation has
    one time limit. Background workers have their own slots and limit (``worker_room``). A model call made inside another
    one (a tool that ranks results) shares its slot and its time.
    """
    from celery import current_task

    from .backends.wire import time_limit
    if getattr(_held, 'on', False):
        yield
        return
    if current_task:
        from .worker_room import slot
        with slot(), time_limit(settings.AI_OWN_WORKER_LIMIT_S):
            yield
        return
    org = str(config.organization_id)
    with _slots_lock:
        if sum(_slots.values()) >= settings.AI_OWN_WEB_CALLS or _slots[org] >= settings.AI_OWN_WEB_CALLS_PER_ORG:
            raise ProviderError('busy')
        _slots[org] += 1
    _held.on = True
    try:
        with time_limit(settings.AI_OWN_WEB_LIMIT_S):
            yield
    finally:
        _held.on = False
        with _slots_lock:
            _slots[org] -= 1
            if not _slots[org]:
                del _slots[org]


# ── Health of the provider in use ─────────────────────────────────────────────

def _breaker_key(config) -> str:
    return f'ai:breaker:org:{config.pk}'


def blocked(config) -> bool:
    """Recent calls kept failing: fail at once instead of holding a worker for each timeout."""
    return int(cache.get(_breaker_key(config)) or 0) >= settings.AI_BREAKER_FAILURES


def note_failure(config, error: ProviderError) -> None:
    if error.code in ('refused', 'unsupported', 'bad_request', 'busy'):      # not about the connection
        return
    key = _breaker_key(config)
    cache.add(key, 0, settings.AI_BREAKER_SECONDS)
    try:
        failures = cache.incr(key)
    except ValueError:
        failures = 1
        cache.set(key, 1, settings.AI_BREAKER_SECONDS)
    if error.code in NEEDS_ATTENTION or failures >= settings.AI_BREAKER_FAILURES:
        _mark(config, error.code)


def note_success(config) -> None:
    from .models import AIProviderConfig
    cache.delete(_breaker_key(config))
    if config.status == AIProviderConfig.Status.FAILED:
        AIProviderConfig.objects.filter(pk=config.pk, updated_at=config.updated_at).update(
            status=AIProviderConfig.Status.CONNECTED, last_error_code='', last_success_at=timezone.now())


def _mark(config, code: str) -> None:
    """Show the failure in the settings and tell the owner once a day. ``updated_at`` guards a newer save."""
    from .models import AIProviderConfig
    try:
        with transaction.atomic():
            changed = AIProviderConfig.objects.filter(pk=config.pk, updated_at=config.updated_at).exclude(
                status=AIProviderConfig.Status.FAILED, last_error_code=code).update(
                status=AIProviderConfig.Status.FAILED, last_error_code=code)
            if not changed or not cache.add(f'ai:provider_alert:{config.pk}', 1, 86_400):
                return
            from apps.notifications.models import Notification
            from apps.organizations.models import Organization
            org = Organization.objects.filter(pk=config.organization_id).first()
            if org is None or org.admin_user_id is None:
                return
            Notification.objects.create(
                user_id=org.admin_user_id, organization=org, title='AI provider problem', event='ai.provider_failed',
                path=f'/w/{org.pk}/settings/ai-provider',
                message=f'{config.get_provider_display()} is not answering for {org.name}. {MESSAGES[code]} '
                        'AI features are unavailable until this is fixed.')
    except Exception:  # noqa: BLE001 - health notes never break the call
        logger.warning('ai.provider: could not note the failure of %s', config.pk, exc_info=True)


# ── Drafts and validation ─────────────────────────────────────────────────────

def get(organization, provider: str):
    from .models import AIProviderConfig
    return AIProviderConfig.objects.filter(organization_id=organization.pk, provider=provider).first()


def draft(organization, provider: str, data: dict, *, need_model: bool = True):
    """
    An unsaved configuration: the stored one with ``data`` on top, validated. An absent or empty ``api_key``
    keeps the stored key, unless the address changes: the stored key is never sent to a new address, because
    whoever types the address could read it there.
    """
    from apps.core.outbound import is_public_url

    from .backends.wire import host_allowed
    from .models import AIProviderConfig
    spec, errors = CATALOGUE[provider], {}
    config = get(organization, provider) or AIProviderConfig(organization_id=organization.pk, provider=provider)
    old_url, stored_key = config.base_url, config.api_key

    if 'base_url' in data and spec.url != 'none':
        config.base_url = data['base_url'].strip().rstrip('/')
    if spec.url == 'required' and not config.base_url:
        errors['base_url'] = ('required', 'Enter the address of your AI server.')
    elif config.base_url:
        try:
            parts = urlsplit(config.base_url)
            clean = parts.hostname and not (parts.username or parts.password or parts.query or parts.fragment)
            _ = parts.port
        except ValueError:
            parts, clean = None, False
        listed = provider == 'local' and host_allowed(config.base_url)
        if not clean or parts.scheme not in ('http', 'https') or re.search(r'[\s\\\x00-\x1f]', config.base_url):
            errors['base_url'] = ('invalid', 'Enter a full address such as https://ai.example.com/v1.')
        elif not listed and parts.scheme != 'https':
            errors['base_url'] = ('https_required', 'The address must start with https://.')
        elif not listed and not is_public_url(config.base_url):
            errors['base_url'] = ('address_blocked', MESSAGES['address_blocked'])

    new_key = (data.get('api_key') or '').strip()
    if new_key:
        if len(new_key) > 500 or not new_key.isascii() or not new_key.isprintable() or ' ' in new_key:
            errors['api_key'] = ('invalid', 'This does not look like an API key.')
        config.api_key, config.key_hint = new_key, new_key[-4:] if len(new_key) >= 12 else ''
    elif data.get('remove_api_key') and spec.key == 'optional':
        config.api_key = config.key_hint = ''
    elif stored_key and config.base_url != old_url:
        errors['api_key'] = ('required_for_new_address', 'Enter the API key again: the address changed.')
    if spec.key == 'required' and not config.api_key:
        errors.setdefault('api_key', ('required', 'Enter an API key.'))

    if 'model' in data:
        config.model = data['model'].strip()
    if config.model and not _MODEL.match(config.model):
        errors['model'] = ('invalid', 'This is not a valid model name.')
    elif need_model and not config.model:
        errors['model'] = ('required', 'Choose a model.')

    if 'options' in data:
        config.options = _options(spec, data['options'] or {}, errors)
    if 'platform_for_missing' in data:
        config.platform_for_missing = bool(data['platform_for_missing'])
    if errors:
        raise ConfigInvalid(errors)
    return config


def _options(spec: Spec, raw: dict, errors: dict) -> dict:
    out = {}
    for name, value in raw.items():
        if name not in spec.options:
            errors[f'options.{name}'[:80]] = ('unknown', 'This provider has no such setting.')
            continue
        if value in (None, ''):
            continue
        ok = True
        if name == 'api_format':
            ok = value in ('openai', 'ollama')
        elif name == 'effort':
            ok = value in EFFORTS
        elif name == 'timeout_s':
            ok = isinstance(value, int) and not isinstance(value, bool) and 5 <= value <= 120
        else:
            value = value.strip() if isinstance(value, str) else value
            ok = isinstance(value, str) and bool(_MODEL.match(value))
        if not ok:
            errors[f'options.{name}'] = ('invalid', 'This value is not valid.')
        out[name] = value
    return out


# ── Connection test ───────────────────────────────────────────────────────────

_PROBE_TOOL = {'name': 'ping', 'description': 'Connection test. Never needed.',
               'parameters': {'type': 'object', 'properties': {'note': {'type': 'string'}}, 'required': []}}


def check(config) -> ProviderError | None:
    """One real call with the key, address and model. None when the assistant can work with it."""
    try:
        with room(config):
            return _check(config)
    except ProviderError as exc:             # no room
        return exc


def _check(config) -> ProviderError | None:
    try:
        backend = build(config)
        ask = [{'role': 'user', 'text': 'Connection test. Reply with the word OK.'}]
        try:
            step = backend.step('', ask, [_PROBE_TOOL], max_tokens=64, timeout=settings.AI_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            error = classify(exc)
            if error.code != 'bad_request':
                return error
            backend.step('', ask, [], max_tokens=64, timeout=settings.AI_TIMEOUT_S)     # does it work without tools?
            return ProviderError('tools_unsupported')
        if not step.text and not step.tool_calls:
            return ProviderError('bad_response')
        if (config.options or {}).get('embedding_model'):
            from .embeddings import EmbeddingUnavailable, _normalise
            try:
                _normalise(backend.embed(['test'])[0])
            except (EmbeddingUnavailable, IndexError, TypeError, ValueError):
                return ProviderError('embedding_unusable')
    except Exception as exc:  # noqa: BLE001
        return classify(exc)
    return None


def models_for(config) -> list[dict]:
    """The provider's own list for this key, so no list is kept in code. Raises ``ProviderError``."""
    try:
        with room(config):
            return build(config).list_models()[:500]
    except Exception as exc:  # noqa: BLE001
        raise classify(exc) from None


# ── Changes ───────────────────────────────────────────────────────────────────

_SAVED = ('api_key', 'key_hint', 'model', 'base_url', 'options', 'platform_for_missing')


def _audit(action, actor, organization, provider, meta=None):
    from apps.core.audit import safe_record
    safe_record(action, category='ai', actor=actor, organization=organization, target_type='AIProviderConfig',
                target_id=provider, meta=meta or {}, source='api')


def _lock(organization):
    from apps.organizations.models import Organization
    Organization.objects.using('default').select_for_update().filter(pk=organization.pk).first()


def _same(a, b, fields=_SAVED) -> bool:
    return all(getattr(a, f) == getattr(b, f) for f in fields)


def record_test(config, error: ProviderError | None, *, actor=None) -> None:
    """Keep the result when what was tested is what is stored (a draft's result is only shown)."""
    from .models import AIProviderConfig
    if error is not None and error.code == 'busy':       # nothing was tried
        return
    _audit('ai.provider_tested', actor, config.organization, config.provider,
           {'ok': error is None, 'code': error.code if error else '', 'model': config.model})
    stored = AIProviderConfig.objects.filter(pk=config.pk).first()
    if stored is None or not _same(stored, config):
        return
    _set_result(stored, error)
    AIProviderConfig.objects.filter(pk=stored.pk, updated_at=stored.updated_at).update(
        status=stored.status, last_error_code=stored.last_error_code, last_tested_at=stored.last_tested_at,
        last_success_at=stored.last_success_at)
    if error is None:
        cache.delete(_breaker_key(stored))


def _set_result(config, error):
    now = timezone.now()
    config.last_tested_at = now
    config.last_error_code = error.code if error else ''
    config.status = config.Status.FAILED if error else config.Status.CONNECTED
    if error is None:
        config.last_success_at = now


def save(organization, provider: str, data: dict, *, activate: bool, actor=None):
    """
    Store a configuration. To switch it on, or to change the one in use, the new values must pass the
    connection test first; otherwise ``ProviderError`` is raised and nothing changes.
    """
    from .models import AIProviderConfig
    config = draft(organization, provider, data)
    before = get(organization, provider)
    in_use = bool(before and before.is_active)
    consent_only = before is not None and _same(before, config, _SAVED[:-1])
    tested = activate and not in_use or in_use and not consent_only
    if tested:
        error = check(config)
        if error:
            _audit('ai.provider_tested', actor, organization, provider,
                   {'ok': False, 'code': error.code, 'model': config.model})
            raise error
    with transaction.atomic(using='default'):
        _lock(organization)
        now_active = AIProviderConfig.objects.filter(organization_id=organization.pk, is_active=True).first()
        previous = now_active.provider if now_active else 'platform'
        stored = get(organization, provider) or AIProviderConfig(organization_id=organization.pk, provider=provider)
        if not tested and stored.is_active and not consent_only:
            raise ProviderError('provider_error')          # switched on while this untested change was under way
        changed = [f for f in _SAVED if getattr(stored, f) != getattr(config, f)]
        for f in _SAVED:
            setattr(stored, f, getattr(config, f))
        stored.updated_by = actor if getattr(actor, 'pk', None) else None
        if tested:
            _set_result(stored, None)
        elif set(changed) - {'platform_for_missing'}:
            stored.status, stored.last_error_code = AIProviderConfig.Status.UNTESTED, ''
        switched = activate and not stored.is_active
        if switched:
            AIProviderConfig.objects.filter(organization_id=organization.pk, is_active=True).update(is_active=False)
            stored.is_active, stored.activated_at = True, timezone.now()
        stored.save()
        _audit('ai.provider_saved', actor, organization, provider,
               {'changed': [f for f in changed if f != 'key_hint'], 'model': stored.model,
                'address': urlsplit(stored.base_url).hostname or ''})
        if switched:
            _audit('ai.provider_activated', actor, organization, provider, {'from': previous, 'model': stored.model})
        if stored.is_active and (switched or set(changed) & {'options', 'platform_for_missing'}):
            transaction.on_commit(lambda: _queue_reembedding(organization), using='default')
    cache.delete(_breaker_key(stored))
    return stored


def deactivate(organization, *, actor=None) -> bool:
    """Back to the platform's AI. The stored configuration stays."""
    from .models import AIProviderConfig
    with transaction.atomic(using='default'):
        _lock(organization)
        row = AIProviderConfig.objects.filter(organization_id=organization.pk, is_active=True).first()
        if row is None:
            return False
        row.is_active = False
        row.updated_by = actor if getattr(actor, 'pk', None) else None
        row.save()
        _audit('ai.provider_deactivated', actor, organization, row.provider, {'to': 'platform'})
        transaction.on_commit(lambda: _queue_reembedding(organization), using='default')
    return True


def delete(organization, provider: str, *, actor=None) -> bool:
    """Forget a configuration and its key. False when there is none; ``ValueError`` while it is in use."""
    from .models import AIProviderConfig
    with transaction.atomic(using='default'):
        _lock(organization)
        row = AIProviderConfig.objects.filter(organization_id=organization.pk, provider=provider).first()
        if row is None:
            return False
        if row.is_active:
            raise ValueError('in use')
        row.delete()
        _audit('ai.provider_deleted', actor, organization, provider)
    return True


def _queue_reembedding(organization) -> None:
    """Vectors of different models cannot be compared: make the organization's passages searchable again."""
    from .tasks import reembed_org_knowledge_task
    try:
        reembed_org_knowledge_task.delay(str(organization.pk))
    except Exception as exc:  # noqa: BLE001 - text search works meanwhile; --embed-pending catches up
        logger.warning('ai.provider: re-embedding not queued org=%s (%s)', organization.pk, type(exc).__name__)
