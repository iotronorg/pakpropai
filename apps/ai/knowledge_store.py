"""
Knowledge retrieval with citations (T-4040c, AI spec §7, AIC-11, ADR-080).

* ``chunk_text`` splits curated text (market packs, markdown) into passages of ~600 tokens at
  headings and paragraphs, carrying one short paragraph over for context.
* ``ingest`` stores one source idempotently: unchanged passages keep their vectors, changed ones
  are re-embedded, passages past the new end are deleted. Without the embedding provider the text
  is stored anyway (full-text search finds it) and a later run fills the vectors in.
* ``retrieve`` is hybrid: pgvector cosine and full-text search over the market's knowledge plus the
  organization's own, merged by reciprocal-rank fusion. If the query cannot be embedded it falls
  back to full-text search alone.

Listings are never served from here: their facts come from search_listings / get_listing.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import re
from dataclasses import dataclass

from django.conf import settings
from django.db import models, transaction

from apps.ai import embeddings
from apps.ai.models import KnowledgeChunk
from apps.ai.vector import CosineDistance

logger = logging.getLogger(__name__)

MAX_CHARS = 2400        # ~600 tokens
CANDIDATES = 20         # per retriever, before fusion
RRF_K = 60

_FENCE = re.compile(r'^[═=─-]{8,}\s*$')
_HEADING = re.compile(r'^#{1,4}\s+(.+?)\s*#*\s*$')
_WORD = re.compile(r'\w+', re.UNICODE)
_STOP = frozenset('''the and for are was what which when where how who why does did can could should would
with from into about this that these those there their have has had will shall may might must you your
any all not but our its per than then them they his her him she use used using get got kya hai hain
mein main aur bhi koi'''.split())
# The same expression as the knowledge_fts_gin index (migration ai 0013), so the index serves it.
_DOCUMENT = "to_tsvector('simple', \"ai_knowledge_chunks\".\"title\" || ' ' || \"ai_knowledge_chunks\".\"section\" || ' ' || \"ai_knowledge_chunks\".\"content\")"


class _TextMatch(models.Func):
    """document @@ to_tsquery('simple', %s); the query is a bound parameter."""
    template = f"{_DOCUMENT} @@ to_tsquery('simple', %(expressions)s)"
    output_field = models.BooleanField()


class _TextRank(models.Func):
    template = f"ts_rank_cd({_DOCUMENT}, to_tsquery('simple', %(expressions)s))"
    output_field = models.FloatField()


class KnowledgeRefused(ValueError):
    pass


class RegionRefused(KnowledgeRefused):
    """The organization's data lives on a regional cluster; the corpus is primary-only (ADR-080)."""


# ── Chunking ─────────────────────────────────────────────────────────────────

def _sections(text: str) -> list[tuple[str, list[str]]]:
    """[(heading, paragraphs)] from markdown headings or ═══ fenced titles (the market packs)."""
    lines = text.replace('\r\n', '\n').split('\n')
    out: list[tuple[str, list[str]]] = [('', [])]
    para: list[str] = []

    def flush():
        if para:
            out[-1][1].append('\n'.join(para).strip())
            para.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        fenced = (_FENCE.match(line) and i + 2 < len(lines) and lines[i + 1].strip()
                  and _FENCE.match(lines[i + 2]))
        heading = _HEADING.match(line)
        if fenced or heading:
            flush()
            out.append(((lines[i + 1] if fenced else heading.group(1)).strip()[:200], []))
            i += 3 if fenced else 1
            continue
        if _FENCE.match(line):
            i += 1
            continue
        if line.strip():
            para.append(line.rstrip())
        else:
            flush()
        i += 1
    flush()
    return [(h, [p for p in ps if p]) for h, ps in out if any(ps)]


def _split_long(paragraph: str) -> list[str]:
    if len(paragraph) <= MAX_CHARS:
        return [paragraph]
    parts, cur = [], ''
    for piece in re.split(r'(?<=[.!?؟۔])\s+|\n', paragraph):
        while len(piece) > MAX_CHARS:
            parts.append(piece[:MAX_CHARS])
            piece = piece[MAX_CHARS:]
        if cur and len(cur) + len(piece) + 1 > MAX_CHARS:
            parts.append(cur)
            cur = ''
        cur = f'{cur} {piece}'.strip() if cur else piece
    if cur:
        parts.append(cur)
    return parts


def chunk_text(text: str) -> list[tuple[str, str]]:
    """[(section, content)] with content ≤ MAX_CHARS."""
    chunks: list[tuple[str, str]] = []
    for heading, paragraphs in _sections(text):
        paras = [p for para in paragraphs for p in _split_long(para)]
        cur: list[str] = []
        for p in paras:
            if cur and sum(len(c) + 2 for c in cur) + len(p) > MAX_CHARS:
                chunks.append((heading, '\n\n'.join(cur)))
                tail = cur[-1]
                cur = [tail] if len(tail) < MAX_CHARS // 3 and len(tail) + len(p) + 2 <= MAX_CHARS else []
            cur.append(p)
        if cur:
            chunks.append((heading, '\n\n'.join(cur)))
    return chunks


def _digest(title: str, section: str, content: str) -> str:
    return hashlib.sha256(f'{title}\x1f{section}\x1f{content}'.encode()).hexdigest()


def _embedding_text(c: KnowledgeChunk) -> str:
    return f'{c.title} — {c.section}\n{c.content}' if c.section else f'{c.title}\n{c.content}'


# ── Ingestion ────────────────────────────────────────────────────────────────

def check_org(organization) -> None:
    """Org knowledge stays in the org's region: the corpus is primary-only (ADR-080)."""
    if organization is None:
        return
    from apps.compliance.regional_router import RegionalDataRouter
    alias = RegionalDataRouter().get_db_alias(organization)
    # The router's effective rule: a region without a configured cluster lives on the primary.
    if alias != 'default' and alias in settings.DATABASES:
        raise RegionRefused(
            f'organization {organization.pk} has {organization.data_residency_region} data residency; '
            'its knowledge cannot be stored on the primary database')


def ingest(*, source: str, title: str, text: str, market: str, organization=None, language: str = 'en',
           version: int = 1, effective_date: dt.date | None = None, review_by: dt.date | None = None,
           skip_sections: re.Pattern | None = None, embed: bool = True, max_passages: int | None = None) -> dict:
    """
    Store one source; ``skip_sections`` drops sections whose heading matches (assistant instructions).

    ``embed=False`` stores the text only and reports the passages still to embed in
    ``pending_embedding`` (the org API embeds them in a background task). ``max_passages``
    refuses text that splits into more passages than that.
    """
    market = (market or '').strip().upper()
    if not re.fullmatch(r'[A-Z]{2}', market):
        raise KnowledgeRefused(f'bad market {market!r}')
    if not source or not title:
        raise KnowledgeRefused('source and title are required')
    check_org(organization)
    pieces = [(h, c) for h, c in chunk_text(text) if not (skip_sections and skip_sections.search(h))]
    if max_passages is not None and len(pieces) > max_passages:
        raise KnowledgeRefused(f'the text splits into {len(pieces)} passages; the limit is {max_passages}')
    stats = {'chunks': len(pieces), 'created': 0, 'changed': 0, 'unchanged': 0, 'deleted': 0,
             'embedded': 0, 'pending_embedding': 0}
    model = embeddings.model_name(organization)
    with transaction.atomic():
        scope = KnowledgeChunk.objects.select_for_update().filter(market=market, organization=organization,
                                                                  source=source)
        existing = {c.position: c for c in scope}
        stats['deleted'] = scope.filter(position__gte=len(pieces)).delete()[0]
        todo: list[KnowledgeChunk] = []
        for position, (section, content) in enumerate(pieces):
            digest = _digest(title, section, content)
            chunk = existing.get(position)
            meta = dict(language=language, version=version, effective_date=effective_date, review_by=review_by)
            if chunk is None:
                chunk = KnowledgeChunk(market=market, organization=organization, source=source,
                                       position=position)
                stats['created'] += 1
            elif chunk.content_sha256 == digest:
                stats['unchanged'] += 1
            else:
                stats['changed'] += 1
            same = chunk.pk and chunk.content_sha256 == digest
            for k, v in meta.items():
                setattr(chunk, k, v)
            if not same:
                chunk.title, chunk.section, chunk.content, chunk.content_sha256 = title, section, content, digest
                chunk.embedding, chunk.embedding_model = None, ''
            chunk.save()
            if chunk.embedding is None or chunk.embedding_model != model:
                todo.append(chunk)
    stats.update(embed_pending(todo) if embed else {'embedded': 0, 'pending_embedding': len(todo)})
    return stats


def _organization(org_id):
    if org_id is None:
        return None
    from apps.organizations.models import Organization
    return Organization.objects.get(pk=org_id)


def outdated(organization=None) -> list[KnowledgeChunk]:
    """Passages of one owner (None: the markets') without a vector of its current model."""
    model = embeddings.model_name(organization)
    if not model:
        return []
    return list(KnowledgeChunk.objects.filter(organization=organization).filter(
        models.Q(embedding__isnull=True) | ~models.Q(embedding_model=model)))


def embed_pending(chunks=None) -> dict:
    """Fill in missing or outdated vectors (all of them when ``chunks`` is None)."""
    if chunks is None:
        totals = {'embedded': 0, 'pending_embedding': 0}
        owners = KnowledgeChunk.objects.order_by().values_list('organization_id', flat=True).distinct()
        for org_id in owners:                  # each organization's text goes to its own provider only (ADR-115)
            for k, v in embed_pending(outdated(_organization(org_id))).items():
                totals[k] += v
        return totals
    if not chunks:
        return {'embedded': 0, 'pending_embedding': 0}
    if len({c.organization_id for c in chunks}) > 1:
        raise ValueError('embed_pending: one organization at a time')
    organization = _organization(chunks[0].organization_id)
    model = embeddings.model_name(organization)
    if not model:                              # no vectors for this organization: text search, nothing pending
        return {'embedded': 0, 'pending_embedding': 0}
    try:
        vectors = embeddings.embed([_embedding_text(c) for c in chunks], embeddings.DOCUMENT, organization)
    except embeddings.EmbeddingUnavailable as exc:
        logger.warning('knowledge: %d passages stored without vectors (%s)', len(chunks), exc)
        return {'embedded': 0, 'pending_embedding': len(chunks)}
    for chunk, vec in zip(chunks, vectors):
        KnowledgeChunk.objects.filter(pk=chunk.pk, content_sha256=chunk.content_sha256).update(
            embedding=vec, embedding_model=model)
    return {'embedded': len(chunks), 'pending_embedding': 0}


def pending_for(*, organization, source: str, market: str | None = None) -> list[KnowledgeChunk]:
    """One organization source's passages that still need a vector for the current model."""
    qs = KnowledgeChunk.objects.filter(organization=organization, source=source).filter(
        models.Q(embedding__isnull=True) | ~models.Q(embedding_model=embeddings.model_name(organization)))
    return list(qs.filter(market=market) if market else qs)


# ── Organization sources (T-4040d) ───────────────────────────────────────────

def org_sources(organization, source: str | None = None) -> list[dict]:
    """One row per (source, market) of an organization's knowledge, newest first."""
    qs = KnowledgeChunk.objects.filter(organization=organization)
    if source is not None:
        qs = qs.filter(source=source)
    model = embeddings.model_name(organization) or '-'
    rows = (qs.values('source', 'market')
            .annotate(passages=models.Count('id'),
                      embedded=models.Count('id', filter=models.Q(embedding__isnull=False, embedding_model=model)),
                      title=models.Max('title'), language=models.Max('language'), version=models.Max('version'),
                      effective_date=models.Max('effective_date'), review_by=models.Max('review_by'),
                      updated_at=models.Max('updated_at'))
            .order_by('-updated_at', 'source', 'market'))
    return list(rows)


def delete_org_source(organization, source: str, market: str | None = None) -> int:
    """Delete an organization source (in one market, or all); returns the passages removed."""
    qs = KnowledgeChunk.objects.filter(organization=organization, source=source)
    if market:
        qs = qs.filter(market=market.upper())
    return qs.delete()[0]


# ── Retrieval ────────────────────────────────────────────────────────────────

@dataclass
class Hit:
    chunk: KnowledgeChunk
    score: float
    distance: float | None
    text_match: bool

    def possibly_outdated(self, today: dt.date) -> bool:
        return bool(self.chunk.review_by and self.chunk.review_by < today)


def _tsquery(query: str) -> str:
    """OR of the query's content words, for to_tsquery('simple', …): \\w tokens only."""
    words = []
    for w in _WORD.findall(query.lower()):
        if len(w) > 2 and w not in _STOP and w not in words:
            words.append(w)
    return ' | '.join(words[:16])


def scope_for(market: str, organization=None):
    q = models.Q(organization__isnull=True)
    if organization is not None and getattr(organization, 'pk', None):
        q |= models.Q(organization=organization)
    return KnowledgeChunk.objects.filter(q, market=(market or '').upper())


def retrieve(query: str, *, market: str, organization=None, k: int | None = None) -> tuple[list[Hit], str]:
    """(hits best first, mode) with mode 'hybrid', 'text' (no query vector) or 'none' (empty query)."""
    k = k or settings.KNOWLEDGE_TOP_K
    query = (query or '').strip()[:1000]
    if not query:
        return [], 'none'
    base = scope_for(market, organization)
    ranks: dict[int, float] = {}
    found: dict[int, Hit] = {}
    mode = 'hybrid'
    try:
        qvec = embeddings.embed_query(query, organization)
    except embeddings.EmbeddingUnavailable:
        qvec, mode = None, 'text'
    if qvec is not None:
        dim = settings.KNOWLEDGE_EMBED_DIM
        vector_hits = (base.filter(embedding__isnull=False, embedding_model=embeddings.model_name(organization))
                       .annotate(distance=CosineDistance('embedding', qvec, dim))
                       .filter(distance__lte=settings.KNOWLEDGE_MAX_DISTANCE)
                       .order_by('distance', 'id')[:CANDIDATES])
        for rank, chunk in enumerate(vector_hits):
            ranks[chunk.pk] = ranks.get(chunk.pk, 0.0) + 1.0 / (RRF_K + rank + 1)
            found[chunk.pk] = Hit(chunk, 0.0, chunk.distance, False)
    tsq = _tsquery(query)
    if tsq:
        text_hits = (base.alias(match=_TextMatch(models.Value(tsq))).filter(match=True)
                     .annotate(text_rank=_TextRank(models.Value(tsq)))
                     .order_by('-text_rank', 'id')[:CANDIDATES])
        for rank, chunk in enumerate(text_hits):
            ranks[chunk.pk] = ranks.get(chunk.pk, 0.0) + 1.0 / (RRF_K + rank + 1)
            if chunk.pk in found:
                found[chunk.pk].text_match = True
            else:
                found[chunk.pk] = Hit(chunk, 0.0, None, True)
    for pk, hit in found.items():
        hit.score = ranks[pk]
    best = sorted(found.values(), key=lambda h: (-h.score, h.chunk.pk))[:k]
    return best, mode
