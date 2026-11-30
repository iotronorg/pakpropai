"""
Text embeddings for knowledge retrieval (T-4040c, owner decision 2026-11-30: Gemini, ADR-080).

``embed(texts, task)`` returns one unit-length vector of ``KNOWLEDGE_EMBED_DIM`` floats per text,
or raises :class:`EmbeddingUnavailable` (no key, provider error, wrong shape). Callers degrade:
ingestion leaves the vector empty for a later run, retrieval falls back to full-text search.
Query vectors are cached for a day (the same question costs one call).
"""
from __future__ import annotations

import hashlib
import logging
import math

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

DOCUMENT, QUERY = 'RETRIEVAL_DOCUMENT', 'RETRIEVAL_QUERY'
BATCH = 50
QUERY_CACHE_S = 86_400


class EmbeddingUnavailable(RuntimeError):
    pass


def model_name() -> str:
    return settings.GEMINI_EMBEDDING_MODEL


def _normalise(values) -> list[float]:
    vec = [float(v) for v in values]
    norm = math.sqrt(sum(v * v for v in vec))
    if len(vec) != settings.KNOWLEDGE_EMBED_DIM or not norm:
        raise EmbeddingUnavailable(f'unexpected embedding shape ({len(vec)} dims)')
    return [v / norm for v in vec]   # reduced-dimension Gemini vectors are not unit length


def _call(texts: list[str], task: str) -> list[list[float]]:
    """One provider call (tests patch this)."""
    from apps.ai.backends.gemini import _api_key
    key = _api_key()
    if not key:
        raise EmbeddingUnavailable('no Gemini API key')
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=int(settings.AI_TIMEOUT_S * 1000)))
    response = client.models.embed_content(
        model=model_name(), contents=texts,
        config=types.EmbedContentConfig(task_type=task, output_dimensionality=settings.KNOWLEDGE_EMBED_DIM))
    return [e.values for e in (response.embeddings or [])]


def embed(texts: list[str], task: str = DOCUMENT) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), BATCH):
        batch = texts[i:i + BATCH]
        try:
            vectors = _call(batch, task)
        except EmbeddingUnavailable:
            raise
        except Exception as exc:   # provider/network errors: never the caller's crash
            logger.warning('embeddings: %s failed: %s', model_name(), type(exc).__name__)
            raise EmbeddingUnavailable(type(exc).__name__) from exc
        if len(vectors) != len(batch):
            raise EmbeddingUnavailable(f'{len(vectors)} vectors for {len(batch)} texts')
        out.extend(_normalise(v) for v in vectors)
    return out


def embed_query(text: str) -> list[float]:
    key = 'kq:' + hashlib.sha256(f'{model_name()}|{text}'.encode()).hexdigest()
    try:
        hit = cache.get(key)
    except Exception:
        hit = None
    if hit:
        return hit
    vec = embed([text], QUERY)[0]
    try:
        cache.set(key, vec, QUERY_CACHE_S)
    except Exception:
        pass
    return vec
