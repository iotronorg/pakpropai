"""
Text from an uploaded knowledge file (T-4040d, KI-141).

Markdown and plain text are decoded as UTF-8. PDFs (owner decision 2026-11-30) first pass the
document checks and malware scan (``apps.core.documents.sanitize_document``: type sniffing,
active content, ClamAV), then pypdf extracts their text page by page, within a page and
character budget. A scanned PDF has no text layer and is refused: OCR is not done here.
"""
from __future__ import annotations

import io
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

TEXT_EXTENSIONS = ('.md', '.markdown', '.txt')
PDF_EXTENSION = '.pdf'
MAX_PDF_PAGES = 300


class FileRefused(ValueError):
    """The message is safe to show."""


def text_from_upload(f) -> str:
    name = (getattr(f, 'name', '') or '').lower()
    limit = settings.KNOWLEDGE_ORG_MAX_CHARS
    if name.endswith(PDF_EXTENSION):
        return _pdf_text(f, limit)
    if not name.endswith(TEXT_EXTENSIONS):
        raise FileRefused('Upload a .md, .txt or .pdf file.')
    if f.size > limit * 4:           # UTF-8: at most 4 bytes a character
        raise FileRefused(f'The file is too large (at most {limit:,} characters).')
    try:
        return f.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise FileRefused('The file is not UTF-8 text.') from None


def _pdf_text(f, limit: int) -> str:
    from apps.core.documents import DocumentRejected, PDF, sanitize_document
    try:
        clean = sanitize_document(f, PDF)
    except DocumentRejected as exc:
        raise FileRefused(str(exc)) from None
    if not clean.is_pdf:
        raise FileRefused('The file is not a PDF.')
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    parts, total = [], 0
    try:
        reader = PdfReader(io.BytesIO(clean.content.read()))
        if len(reader.pages) > MAX_PDF_PAGES:
            raise FileRefused(f'The PDF has more than {MAX_PDF_PAGES} pages. Split it into smaller files.')
        for page in reader.pages:
            text = (page.extract_text() or '').strip()
            if text:
                parts.append(text)
                total += len(text) + 2
            if total > limit:
                raise FileRefused(f'The PDF has more than {limit:,} characters of text. Split it into smaller files.')
    except FileRefused:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as exc:
        logger.info('knowledge: unreadable PDF (%s)', type(exc).__name__)
        raise FileRefused('The PDF could not be read.') from None
    text = '\n\n'.join(parts)
    if not text.strip():
        raise FileRefused('The PDF has no text layer (a scan?). Upload a text PDF or the text itself.')
    return text
