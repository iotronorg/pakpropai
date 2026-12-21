"""OpenAPI descriptions of the AI usage endpoints (T-1091, KI-037); keep in step with ``views.py``."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description="Refused; `detail` and `error_info` (ADR-017)")

ORG = OpenApiParameter('org', str, description='Platform admins: the organization (UUID)')

token_budget = extend_schema(parameters=[ORG], responses={200: inline_serializer('TokenBudgetStatus', {
    'used': s.IntegerField(), 'limit': s.IntegerField(), 'percent': s.FloatField(),
    'state': s.CharField(help_text='ok | warning | throttled | hard_limit'),
    'enforced': s.BooleanField(help_text='ADR-115: false while the organization uses its own AI provider; its '
                                         'usage is recorded but the plan limit does not stop it'),
    'stopped': inline_serializer('AIStopState', {
        'scope': s.ChoiceField(['platform', 'market', 'organization']), 'since': s.DateTimeField()},
        allow_null=True, help_text='FBG-140: the stop of the assistant in force for this organization, or null')}),
    400: ERROR, 404: ERROR},
    description='The organization\'s sliding-window token budget; `org` is required for platform admins.')
token_usage = extend_schema(
    parameters=[ORG, OpenApiParameter('start', OpenApiTypes.DATETIME, description="Without an offset: the organization's local time (UTC across every organization)"),
                OpenApiParameter('end', OpenApiTypes.DATETIME, description='Inclusive; read like start'),
                OpenApiParameter('intent', str), OpenApiParameter('model', str)],
    responses={200: inline_serializer('TokenUsageStats', {
        'total_tokens_in': s.IntegerField(), 'total_tokens_out': s.IntegerField(), 'total_calls': s.IntegerField(),
        'cache_hits': s.IntegerField(), 'cache_hit_rate': s.FloatField(help_text='Percent'),
        'estimated_usd_cost': s.FloatField(allow_null=True, help_text='Null when a model has no price'),
        'estimated_savings_usd': s.FloatField(allow_null=True)}), 404: ERROR},
    description='Platform admins: the whole platform unless `org` is given.')


# ── Organization knowledge (T-4040d, ADR-081) ────────────────────────────────

class KnowledgeSourceSerializer(s.Serializer):
    source = s.CharField()
    market = s.CharField()
    title = s.CharField()
    language = s.CharField()
    version = s.IntegerField()
    effective_date = s.DateField(allow_null=True)
    review_by = s.DateField(allow_null=True)
    passages = s.IntegerField()
    embedded = s.IntegerField(help_text='Passages with a vector; the rest are found by text search only')
    updated_at = s.DateTimeField()


_MARKET = OpenApiParameter('market', str, description='Two-letter market code (default: every market)')

knowledge_list = extend_schema(
    tags=['AI knowledge'], operation_id='ai_knowledge_list',
    responses={200: inline_serializer('KnowledgeSourceList', {
        'results': KnowledgeSourceSerializer(many=True),
        'limits': inline_serializer('KnowledgeLimits', {
            'max_sources': s.IntegerField(), 'max_passages': s.IntegerField(),
            'max_chars_per_source': s.IntegerField(), 'max_pdf_pages': s.IntegerField(), 'max_pdf_bytes': s.IntegerField()})}), 403: ERROR, 404: ERROR},
    description="Org owners and admins: the organization's own knowledge sources (FAQs, project notes). "
                "The assistant cites them in this organization's conversations only.")
knowledge_upload = extend_schema(
    tags=['AI knowledge'],
    responses={201: inline_serializer('KnowledgeSaved', {
        'source': s.CharField(), 'market': s.CharField(), 'title': s.CharField(),
        'replaced': s.BooleanField(), 'passages': s.IntegerField(), 'created': s.IntegerField(),
        'changed': s.IntegerField(), 'unchanged': s.IntegerField(), 'deleted': s.IntegerField(),
        'pending_embedding': s.IntegerField(help_text='Embedded in the background; searchable as text now')}),
        200: OpenApiResponse(description='An existing source was replaced (same body)'),
        400: OpenApiResponse(description='`error_info.field_codes.file` (FBG-166): unsupported_type, not_a_pdf, '
                             'not_utf8, too_large (`limits.max_pdf_bytes`), too_many_characters '
                             '(`limits.max_chars_per_source`), too_many_pages (`limits.max_pdf_pages`), '
                             'no_text_layer (a scan), unreadable_pdf, encrypted, invalid_pdf, uninspectable, '
                             'active_content, malware, scanner_unavailable, empty'), 403: ERROR, 404: ERROR,
        409: OpenApiResponse(description='The organization keeps its data on a regional cluster '
                                         '(`code` knowledge_region_unsupported)'),
        429: ERROR},
    description='Create or replace a source from Markdown or plain text: JSON `text`, or a `.md`/`.txt` '
                'or text PDF `file` (multipart; PDFs pass the document checks and malware scan first). Sending the same `source` again replaces it; unchanged passages '
                'keep their vectors. Rate-limited (`KNOWLEDGE_UPLOAD_RATE`).')
knowledge_detail = extend_schema(
    tags=['AI knowledge'], parameters=[_MARKET],
    responses={200: inline_serializer('KnowledgeSourceDetail', {
        'results': KnowledgeSourceSerializer(many=True),
        'passages': inline_serializer('KnowledgePassage', {
            'market': s.CharField(), 'position': s.IntegerField(), 'section': s.CharField(),
            'content': s.CharField(), 'embedded': s.BooleanField()}, many=True)}), 403: ERROR, 404: ERROR},
    description='One source with its passages, as the assistant sees them.')
knowledge_delete = extend_schema(
    tags=['AI knowledge'], parameters=[_MARKET], responses={204: None, 403: ERROR, 404: ERROR},
    description='Delete a source (in one market with `market`, otherwise in all). The assistant stops '
                'citing it at once.')
