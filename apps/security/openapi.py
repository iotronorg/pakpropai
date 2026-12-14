"""OpenAPI descriptions of the security admin endpoints (T-1091, KI-037); keep in step with ``views.py``."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description="Refused; `detail` and `error_info` (ADR-017)")

events = extend_schema(
    operation_id='security_events_list',
    parameters=[OpenApiParameter('event_type', str, description='One event type'),
                OpenApiParameter('ip', str, description='One IP address'),
                OpenApiParameter('org_id', str, description='One organization id')],
    description='Security events, newest first (FBG-121).')
chain_verify = extend_schema(
    parameters=[OpenApiParameter('limit', int, description='1–10000, default 1000')],
    responses={200: inline_serializer('SecurityChainVerify', {
        'valid': s.BooleanField(), 'message': s.CharField(), 'records_checked': s.IntegerField()}), 403: ERROR},
    description='Checks the hash chain of the newest `limit` audit trail events, which include the security events; '
                '`records_checked` is the number actually read (FBG-123, KI-123).')
