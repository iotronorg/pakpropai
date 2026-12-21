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
    """The message is safe to show; ``code`` says it in the reader's language (FBG-166)."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


TYPES = 'Upload a .md, .txt or .pdf file.'
# The shared document check's refusals of something that is not a PDF: here only PDFs are accepted.
_NOT_A_PDF = ('unsupported_type', 'type_mismatch', 'bad_image')


def text_from_upload(f) -> str:
    name = (getattr(f, 'name', '') or '').lower()
    limit = settings.KNOWLEDGE_ORG_MAX_CHARS
    if name.endswith(PDF_EXTENSION):
        return _pdf_text(f, limit)
    if not name.endswith(TEXT_EXTENSIONS):
        raise FileRefused(TYPES, 'unsupported_type')
    if f.size > limit * 4:           # UTF-8: at most 4 bytes a character
        raise FileRefused(f'The file is too large (at most {limit:,} characters).', 'too_many_characters')
    try:
        return f.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise FileRefused('The file is not UTF-8 text.', 'not_utf8') from None


def _pdf_text(f, limit: int) -> str:
    from apps.core.documents import DocumentRejected, PDF, sanitize_document
    try:
        clean = sanitize_document(f, PDF)
    except DocumentRejected as exc:
        if exc.reason in _NOT_A_PDF:
            raise FileRefused(f'The file is not a PDF. {TYPES}', 'not_a_pdf') from None
        raise FileRefused(str(exc), exc.reason) from None
    if not clean.is_pdf:
        raise FileRefused(f'The file is not a PDF. {TYPES}', 'not_a_pdf')
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    parts, total = [], 0
    try:
        reader = PdfReader(io.BytesIO(clean.content.read()))
        if len(reader.pages) > MAX_PDF_PAGES:
            raise FileRefused(f'The PDF has more than {MAX_PDF_PAGES} pages. Split it into smaller files.', 'too_many_pages')
        for page in reader.pages:
            text = (page.extract_text() or '').strip()
            if text:
                parts.append(text)
                total += len(text) + 2
            if total > limit:
                raise FileRefused(f'The PDF has more than {limit:,} characters of text. Split it into smaller files.',
                                  'too_many_characters')
    except FileRefused:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as exc:
        logger.info('knowledge: unreadable PDF (%s)', type(exc).__name__)
        raise FileRefused('The PDF could not be read.', 'unreadable_pdf') from None
    text = '\n\n'.join(parts)
    if not text.strip():
        raise FileRefused('The PDF has no text layer (a scan?). Upload a text PDF or the text itself.',
                          'no_text_layer')
    return text
