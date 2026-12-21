"""
AI provider settings of an organization (ADR-115). Owners and org admins of the active organization only
(``X-Organization-ID`` is checked against membership); the organization is never taken from the body.

    GET    ai/providers/                 the five providers, their state, and which one is in use
    PUT    ai/providers/<provider>/      save; ``activate`` also switches to it (after a passed test)
    DELETE ai/providers/<provider>/      forget the settings and key (not while in use)
    POST   ai/providers/<provider>/test/    try the stored settings, or a draft, with one real call
    POST   ai/providers/<provider>/models/  the models the key can use
    POST   ai/providers/use-platform/    back to the platform's AI

Keys are write-only: responses carry ``has_api_key`` and the last four characters.
"""
from __future__ import annotations

from datetime import timedelta

from django.db.models import Count, Sum
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers as s
from rest_framework.exceptions import ErrorDetail, NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import ApiError
from apps.core.permissions import IsOrgAdmin, get_admin_org
from apps.core.throttles import AIProviderThrottle

from . import providers as P
from .backends.errors import MESSAGES, ProviderError
from .models import AIInteraction, AIProviderConfig

ERROR = OpenApiResponse(description='Refused; `detail` and `error_info` (ADR-017)')
STATES = ('not_configured', 'incomplete', 'untested', 'failed', 'connected', 'active')
USAGE_DAYS = 30


# ── Schema ────────────────────────────────────────────────────────────────────

class AIProviderOptionsSerializer(s.Serializer):
    api_format = s.ChoiceField(['openai', 'ollama'], required=False, help_text='Local: the API the server speaks')
    vision_model = s.CharField(required=False, allow_blank=True, max_length=120)
    transcription_model = s.CharField(required=False, allow_blank=True, max_length=120)
    embedding_model = s.CharField(required=False, allow_blank=True, max_length=120)
    timeout_s = s.IntegerField(required=False, allow_null=True, min_value=5, max_value=120)
    effort = s.ChoiceField(P.EFFORTS, required=False, allow_blank=True, help_text='Claude: how much the model thinks')


class AIProviderDraftSerializer(s.Serializer):
    api_key = s.CharField(required=False, allow_blank=True, max_length=500, write_only=True,
                          help_text='Write-only. Empty keeps the stored key; needed again when base_url changes')
    remove_api_key = s.BooleanField(required=False, default=False, help_text='Local: forget the stored key')
    model = s.CharField(required=False, allow_blank=True, max_length=120)
    base_url = s.CharField(required=False, allow_blank=True, max_length=300, help_text='Local (required), OpenAI (optional)')
    options = AIProviderOptionsSerializer(required=False)
    platform_for_missing = s.BooleanField(required=False, help_text="Allow the platform's AI for voice notes and "
                                          'knowledge search when this provider cannot do them')


class AIProviderSaveSerializer(AIProviderDraftSerializer):
    activate = s.BooleanField(required=False, default=False)


class AIProviderCapabilitiesSerializer(s.Serializer):
    chat = s.BooleanField()
    tools = s.BooleanField()
    json = s.BooleanField()
    vision = s.BooleanField()
    transcription = s.BooleanField()
    embeddings = s.BooleanField()


class AIProviderUsageSerializer(s.Serializer):
    calls = s.IntegerField()
    tokens_in = s.IntegerField()
    tokens_out = s.IntegerField()


class AIProviderSerializer(s.Serializer):
    provider = s.ChoiceField(AIProviderConfig.Provider.choices)
    state = s.ChoiceField(STATES, help_text='`active` is in use. An active provider with `last_error_code` is failing')
    is_active = s.BooleanField()
    has_api_key = s.BooleanField()
    key_hint = s.CharField(allow_blank=True, help_text='Last four characters of the stored key')
    model = s.CharField(allow_blank=True)
    base_url = s.CharField(allow_blank=True)
    options = AIProviderOptionsSerializer()
    platform_for_missing = s.BooleanField()
    capabilities = AIProviderCapabilitiesSerializer()
    api_key_required = s.BooleanField()
    base_url_mode = s.ChoiceField(['required', 'optional', 'none'])
    accepted_options = s.ListField(child=s.CharField())
    last_error_code = s.CharField(allow_blank=True)
    last_tested_at = s.DateTimeField(allow_null=True)
    last_success_at = s.DateTimeField(allow_null=True)
    updated_at = s.DateTimeField(allow_null=True)
    usage = AIProviderUsageSerializer(help_text=f"Calls answered with the organization's own settings, {USAGE_DAYS} days")


class AIProviderListSerializer(s.Serializer):
    active = s.ChoiceField(AIProviderConfig.Provider.choices, allow_null=True, help_text="Null: the platform's AI is used")
    results = AIProviderSerializer(many=True)


class AIProviderTestSerializer(s.Serializer):
    ok = s.BooleanField()
    code = s.ChoiceField(list(MESSAGES), allow_blank=True)
    message = s.CharField(allow_blank=True)


class AIProviderModelSerializer(s.Serializer):
    id = s.CharField()
    label = s.CharField()


class AIProviderModelsSerializer(s.Serializer):
    results = AIProviderModelSerializer(many=True)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _org(request):
    org = get_admin_org(request.user)
    if org is None:
        raise NotFound('No organization found.')
    return org


def _provider(name: str) -> str:
    if name not in P.CATALOGUE:
        raise NotFound('No such AI provider.')
    return name


def _field_errors(exc: P.ConfigInvalid):
    return ValidationError({name: [ErrorDetail(message, code=code)] for name, (code, message) in exc.errors.items()})


def _state(config) -> str:
    if config.is_active:
        return 'active'
    spec = P.CATALOGUE[config.provider]
    if not config.model or (spec.key == 'required' and not config.api_key) or \
            (spec.url == 'required' and not config.base_url):
        return 'incomplete'
    return config.status


def _row(provider: str, config, usage: dict) -> dict:
    spec = P.CATALOGUE[provider]
    shown = config or AIProviderConfig(provider=provider)
    return {
        'provider': provider, 'state': _state(config) if config else 'not_configured', 'is_active': shown.is_active,
        'has_api_key': bool(shown.api_key), 'key_hint': shown.key_hint, 'model': shown.model,
        'base_url': shown.base_url, 'options': shown.options, 'platform_for_missing': shown.platform_for_missing,
        'capabilities': P.capabilities(shown), 'api_key_required': spec.key == 'required', 'base_url_mode': spec.url,
        'accepted_options': list(spec.options), 'last_error_code': shown.last_error_code,
        'last_tested_at': shown.last_tested_at, 'last_success_at': shown.last_success_at,
        'updated_at': shown.updated_at if config else None,
        'usage': {k: usage.get(k) or 0 for k in ('calls', 'tokens_in', 'tokens_out')},
    }


def _payload(org) -> dict:
    stored = {c.provider: c for c in AIProviderConfig.objects.filter(organization_id=org.pk)}
    since = timezone.now() - timedelta(days=USAGE_DAYS)
    usage = {r['provider']: r for r in AIInteraction.objects.filter(
        organization_id=org.pk, own_provider=True, created_at__gte=since).order_by().values('provider').annotate(
        calls=Count('id'), tokens_in=Sum('prompt_tokens'), tokens_out=Sum('response_tokens'))}
    return {'active': next((c.provider for c in stored.values() if c.is_active), None),
            'results': [_row(p, stored.get(p), usage.get(p, {})) for p in P.CATALOGUE]}


class _Base(APIView):
    permission_classes = [IsAuthenticated, IsOrgAdmin]

    def get_throttles(self):
        return super().get_throttles() if self.request.method in ('GET', 'DELETE') else [AIProviderThrottle()]

    @staticmethod
    def body(request, serializer):
        ser = serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return ser.validated_data

    @staticmethod
    def draft(request, org, provider, **kwargs):
        try:
            return P.draft(org, provider, _Base.body(request, AIProviderDraftSerializer), **kwargs)
        except P.ConfigInvalid as exc:
            raise _field_errors(exc) from None


# ── Views ─────────────────────────────────────────────────────────────────────

class AIProviderListView(_Base):
    @extend_schema(tags=['AI providers'], operation_id='ai_providers_list',
                   responses={200: AIProviderListSerializer, 403: ERROR},
                   description='Owners and org admins. Keys are never returned.')
    def get(self, request):
        return Response(_payload(_org(request)))


class AIProviderDetailView(_Base):
    @extend_schema(tags=['AI providers'], operation_id='ai_providers_save', request=AIProviderSaveSerializer,
                   responses={200: AIProviderListSerializer, 400: ERROR, 403: ERROR, 404: ERROR, 409: ERROR, 429: ERROR},
                   description='Fields left out keep their stored value. With `activate`, or when the provider is in '
                               'use, the new settings must pass the connection test; otherwise nothing is saved and the '
                               'answer is 409 `ai_provider.<code>` (the codes of the test).')
    def put(self, request, provider):
        org = _org(request)
        _provider(provider)
        data = dict(self.body(request, AIProviderSaveSerializer))
        try:
            P.save(org, provider, data, activate=data.pop('activate'), actor=request.user)
        except P.ConfigInvalid as exc:
            raise _field_errors(exc) from None
        except ProviderError as exc:
            raise ApiError(exc.message, f'ai_provider.{exc.code}', 409) from None
        return Response(_payload(org))

    @extend_schema(tags=['AI providers'], operation_id='ai_providers_delete',
                   responses={200: AIProviderListSerializer, 403: ERROR, 404: ERROR, 409: ERROR},
                   description='409 `ai_provider.in_use` while the provider is in use.')
    def delete(self, request, provider):
        org = _org(request)
        try:
            if not P.delete(org, _provider(provider), actor=request.user):
                raise NotFound('This provider is not set up.')
        except ValueError:
            raise ApiError('This provider is in use. Switch to another one first.', 'ai_provider.in_use', 409) from None
        return Response(_payload(org))


class AIProviderTestView(_Base):
    @extend_schema(tags=['AI providers'], operation_id='ai_providers_test', request=AIProviderDraftSerializer,
                   responses={200: AIProviderTestSerializer, 400: ERROR, 403: ERROR, 404: ERROR, 429: ERROR},
                   description='One real call. Fields in the body are tried without being saved; the result is stored '
                               'only when they equal the stored settings.')
    def post(self, request, provider):
        org = _org(request)
        config = self.draft(request, org, _provider(provider))
        error = P.check(config)
        P.record_test(config, error, actor=request.user)
        return Response({'ok': error is None, 'code': error.code if error else '',
                         'message': error.message if error else ''})


class AIProviderModelsView(_Base):
    @extend_schema(tags=['AI providers'], operation_id='ai_providers_models', request=AIProviderDraftSerializer,
                   responses={200: AIProviderModelsSerializer, 400: ERROR, 403: ERROR, 404: ERROR, 409: ERROR, 429: ERROR},
                   description="The provider's own list, read with the stored or the given key. 409 "
                               '`ai_provider.<code>` when it cannot be read; a model name can always be typed.')
    def post(self, request, provider):
        config = self.draft(request, _org(request), _provider(provider), need_model=False)
        try:
            return Response({'results': P.models_for(config)})
        except ProviderError as exc:
            raise ApiError(exc.message, f'ai_provider.{exc.code}', 409) from None


class AIProviderUsePlatformView(_Base):
    @extend_schema(tags=['AI providers'], operation_id='ai_providers_use_platform', request=None,
                   responses={200: AIProviderListSerializer, 403: ERROR, 429: ERROR},
                   description="Stop using the organization's own provider. Its settings are kept.")
    def post(self, request):
        org = _org(request)
        P.deactivate(org, actor=request.user)
        return Response(_payload(org))
