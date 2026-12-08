"""OpenAPI descriptions of the platform configuration endpoint (T-1091, KI-037); keep in step with ``views.py``."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description="Refused; `detail` and `error_info` (ADR-017)")

CONFIG = OpenApiResponse(OpenApiTypes.OBJECT, description=(
    'Every configuration key with the value the platform uses (secrets read `__configured__` when set, else '
    'empty), plus `setup_complete` (boolean), `missing_required` (list of keys), `sources` (key → `db`, `env` '
    'or `default`, FBG-124) and `read_only` (keys set by the environment only; PATCH skips them).'))
config = extend_schema(operation_id='config_retrieve', responses={200: CONFIG, 403: ERROR},
                       description='Super and ops admins (FBG-119).')
config_update = extend_schema(request=OpenApiTypes.OBJECT, responses={200: CONFIG, 400: ERROR, 403: ERROR},
                              description='Body: `{key: value}`. Unknown keys, read-only keys and the masked value '
                                          'are skipped. Switching a frozen module on (`feature_deal_lock`, '
                                          '`feature_voice_calls`, `feature_syndication`, `scraper_search_enabled`) '
                                          'is refused with `config.frozen_flag` unless the deploy lists it in '
                                          '`CONFIG_UNFROZEN_FLAGS` (FBG-119). Changes are audited by key (FBG-120).')
