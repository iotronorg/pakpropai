"""
Organization knowledge API (T-4040d, KI-138, ADR-081).

Org owners and admins load their own FAQs and project notes into the knowledge store, so the
assistant can answer from them with citations in their organization's conversations only
(``knowledge_store.scope_for``). Markdown or plain text, as JSON ``text`` or an uploaded
``.md``/``.txt`` file. The text is stored at once (full-text search finds it) and embedded in
a background task.

    GET    /api/v1/ai/knowledge/                  the active organization's sources
    POST   /api/v1/ai/knowledge/                  create or replace a source
    GET    /api/v1/ai/knowledge/<source>/         one source with its passages (?market=)
    DELETE /api/v1/ai/knowledge/<source>/         delete a source (?market= for one market)
"""
from __future__ import annotations

import logging
import re

from django.conf import settings
from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import ErrorDetail, NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsOrgAdmin, get_admin_org
from apps.core.throttles import KnowledgeUploadThrottle

from . import knowledge_store as K
from . import openapi as API
from .models import KnowledgeChunk

logger = logging.getLogger(__name__)

SOURCE_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,99}$')
_LANGUAGE_RE = re.compile(r'^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$')
# Characters Postgres text cannot hold or that only hide content (C0 controls except tab/newline).
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def _org(request):
    org = get_admin_org(request.user)
    if org is None:
        raise NotFound('No organization found.')
    return org


def _market_param(value) -> str | None:
    if not value:
        return None
    from apps.markets.registry import MARKET_REGISTRY
    code = str(value).strip().upper()
    if code not in MARKET_REGISTRY:
        raise ValidationError({'market': [f'Unknown market {code[:8]!r}.']})
    return code


class KnowledgeUploadSerializer(serializers.Serializer):
    source = serializers.CharField(max_length=100, help_text='Stable key, e.g. "faq" or "project-skyline": '
                                   'lower-case letters, digits, ".", "_" and "-". Sending it again replaces the text.')
    title = serializers.CharField(max_length=200, help_text='Shown in citations')
    text = serializers.CharField(required=False, trim_whitespace=False, help_text='Markdown or plain text')
    file = serializers.FileField(required=False, help_text='.md or .txt (UTF-8), or a text PDF (instead of text)')
    market = serializers.CharField(required=False, max_length=2,
                                   help_text="Market code; defaults to the organization's market")
    language = serializers.CharField(required=False, default='en', max_length=12)
    source_version = serializers.IntegerField(required=False, default=1, min_value=1, max_value=1_000_000)
    effective_date = serializers.DateField(required=False, allow_null=True, default=None)
    review_by = serializers.DateField(required=False, allow_null=True, default=None,
                                      help_text='After this date answers say the passage may be outdated')

    def validate_source(self, value):
        value = value.strip().lower()
        if not SOURCE_RE.match(value) or value.startswith('market.'):
            raise ValidationError('Use lower-case letters, digits, ".", "_" and "-" (not starting with "market.").')
        return value

    def validate_title(self, value):
        value = _CONTROL.sub('', value).strip()
        if not value:
            raise ValidationError('A title is required.')
        return value

    def validate_language(self, value):
        if not _LANGUAGE_RE.match(value.strip()):
            raise ValidationError('Use a language code such as "en", "ur" or "ar".')
        return value.strip()

    def validate_file(self, f):
        from .knowledge_files import FileRefused, text_from_upload
        try:
            return text_from_upload(f)
        except FileRefused as exc:
            raise ValidationError(str(exc), code=exc.code) from None

    def validate(self, attrs):
        has_text, has_file = attrs.get('text') is not None, attrs.get('file') is not None
        if has_text == has_file:
            raise ValidationError({'text': ['Send either text or file.']})
        text = _CONTROL.sub('', attrs.pop('file', None) if has_file else attrs.pop('text'))
        if not text.strip():
            raise ValidationError({'text': [ErrorDetail('The text is empty.', code='empty')]})
        if len(text) > settings.KNOWLEDGE_ORG_MAX_CHARS:
            raise ValidationError({'text': [ErrorDetail(f'At most {settings.KNOWLEDGE_ORG_MAX_CHARS:,} characters.',
                                                        code='too_many_characters')]})
        attrs['text'] = text
        eff, review = attrs.get('effective_date'), attrs.get('review_by')
        if eff and review and review < eff:
            raise ValidationError({'review_by': ['Must not be before effective_date.']})
        return attrs


class OrgKnowledgeView(APIView):
    # Default parsers: JSON (masked by PIIMaskingMiddleware) and the masked form parsers (KI-094).
    permission_classes = [IsAuthenticated, IsOrgAdmin]

    def get_throttles(self):
        return [KnowledgeUploadThrottle()] if self.request.method == 'POST' else super().get_throttles()

    @API.knowledge_list
    def get(self, request):
        org = _org(request)
        return Response({'results': K.org_sources(org), 'limits': _limits()})

    @API.knowledge_upload
    @extend_schema(request={'application/json': KnowledgeUploadSerializer,
                            'multipart/form-data': KnowledgeUploadSerializer})
    def post(self, request):
        org = _org(request)
        ser = KnowledgeUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if 'file' in request.data:
            d['text'] = _mask_like_a_body(request, d['text'])
        market = _market_param(d.get('market')) or getattr(org, 'market_id', None)
        if not market:
            raise ValidationError({'market': ['The organization has no market; send market.']})
        source = d['source']
        try:
            K.check_org(org)
        except K.RegionRefused:
            return Response({'detail': 'Your organization keeps its data in its own region; '
                                       'organization knowledge is not available there yet.',
                             'code': 'knowledge_region_unsupported'}, status=status.HTTP_409_CONFLICT)

        with transaction.atomic():
            # One upload per organization at a time, so the limits below cannot be raced past.
            from apps.organizations.models import Organization
            Organization.objects.select_for_update().filter(pk=org.pk).first()
            mine = KnowledgeChunk.objects.filter(organization=org)
            this = mine.filter(source=source, market=market)
            replacing = this.exists()
            sources = mine.values('source', 'market').distinct().count()
            if not replacing and sources >= settings.KNOWLEDGE_ORG_MAX_SOURCES:
                raise ValidationError({'source': [
                    f'The organization already has {sources} sources (the limit). Delete one first.']})
            room = settings.KNOWLEDGE_ORG_MAX_PASSAGES - (mine.count() - this.count())
            try:
                stats = K.ingest(source=source, title=d['title'], text=d['text'], market=market,
                                 organization=org, language=d['language'], version=d['source_version'],
                                 effective_date=d['effective_date'], review_by=d['review_by'],
                                 embed=False, max_passages=max(room, 0))
            except K.KnowledgeRefused as exc:      # the passage limit (the region was checked above)
                raise ValidationError({'text': [f'{exc} (organization limit {settings.KNOWLEDGE_ORG_MAX_PASSAGES:,} '
                                                'passages).']}) from None
            if stats['pending_embedding']:
                transaction.on_commit(lambda: _queue_embedding(org, source, market))
            _audit('ai.knowledge_saved', request.user, org, source, market,
                   {k: stats[k] for k in ('chunks', 'created', 'changed', 'unchanged', 'deleted')})

        body = {'source': source, 'market': market, 'title': d['title'], 'replaced': replacing,
                'passages': stats['chunks'], 'created': stats['created'], 'changed': stats['changed'],
                'unchanged': stats['unchanged'], 'deleted': stats['deleted'],
                'pending_embedding': stats['pending_embedding']}
        return Response(body, status=status.HTTP_200_OK if replacing else status.HTTP_201_CREATED)


class OrgKnowledgeSourceView(APIView):
    permission_classes = [IsAuthenticated, IsOrgAdmin]

    def _scope(self, request, source):
        if not SOURCE_RE.match(source):
            raise NotFound('No such knowledge source.')
        return _org(request), _market_param(request.query_params.get('market'))

    @API.knowledge_detail
    def get(self, request, source):
        org, market = self._scope(request, source)
        rows = [r for r in K.org_sources(org, source) if not market or r['market'] == market]
        if not rows:
            raise NotFound('No such knowledge source.')
        qs = KnowledgeChunk.objects.filter(organization=org, source=source).order_by('market', 'position')
        if market:
            qs = qs.filter(market=market)
        from . import embeddings
        model = embeddings.model_name(org) or '-'
        passages = [{'market': c.market, 'position': c.position, 'section': c.section, 'content': c.content,
                     'embedded': c.embedding is not None and c.embedding_model == model}
                    for c in qs.only('market', 'position', 'section', 'content', 'embedding', 'embedding_model')]
        return Response({'results': rows, 'passages': passages})

    @API.knowledge_delete
    def delete(self, request, source):
        org, market = self._scope(request, source)
        with transaction.atomic():
            removed = K.delete_org_source(org, source, market)
            if not removed:
                raise NotFound('No such knowledge source.')
            _audit('ai.knowledge_deleted', request.user, org, source, market or '*', {'passages': removed})
        return Response(status=status.HTTP_204_NO_CONTENT)


def _mask_like_a_body(request, text: str) -> str:
    """
    A file's text gets the same PII masking as a JSON `text` field (T-1033, KI-094), so the two
    ways of uploading behave the same. Exempt paths and allow-listed fields pass unchanged.
    """
    from apps.compliance.middleware import allowed_fields, is_exempt, mask_fields, report_detections
    if is_exempt(request.path_info):
        return text
    masked, detections = mask_fields({'text': text}, allowed_fields(request.method, request.path_info))
    if detections:
        report_detections(request, detections)
    return masked['text']


def _queue_embedding(org, source, market) -> None:
    """The text is saved and searchable already: a broker problem must not fail the upload."""
    from .tasks import embed_org_knowledge_task
    try:
        embed_org_knowledge_task.delay(str(org.pk), source, market)
    except Exception as exc:  # noqa: BLE001 - `ingest_knowledge --embed-pending` catches up
        logger.warning('knowledge: embedding not queued org=%s source=%s (%s)', org.pk, source, type(exc).__name__)


def _limits() -> dict:
    from apps.core.documents import DOCUMENT_MAX_BYTES

    from .knowledge_files import MAX_PDF_PAGES
    return {'max_sources': settings.KNOWLEDGE_ORG_MAX_SOURCES, 'max_passages': settings.KNOWLEDGE_ORG_MAX_PASSAGES,
            'max_chars_per_source': settings.KNOWLEDGE_ORG_MAX_CHARS,
            # FBG-166: the numbers behind the refusals `too_many_pages` and `too_large`
            'max_pdf_pages': MAX_PDF_PAGES, 'max_pdf_bytes': DOCUMENT_MAX_BYTES}


def _audit(action, user, org, source, market, meta):
    from apps.core.audit import safe_record
    safe_record(action, category='ai', actor=user, organization=org, target_type='KnowledgeSource',
                target_id=f'{market}:{source}', meta=meta, source='api')
