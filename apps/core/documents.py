"""
Document upload sanitiser (KI-058, ADR-076). Every verification document
(an image or PDF sent for OCR) goes through :func:`sanitize_document` before it
reaches storage, an archive or an LLM.

1. Size: at most ``max_bytes`` are read (``DOCUMENT_MAX_BYTES``).
2. The type comes from the bytes (magic numbers). A declared type (client
   Content-Type, WhatsApp ``mime_type``) must agree with them.
3. Images are re-encoded through :func:`apps.core.images.sanitize_image`
   (pixel budget, EXIF/GPS/XMP and appended payloads removed).
4. PDFs cannot be re-encoded without a PDF library, so they are **inspected and
   passed through unchanged**, or refused:
   - the header ``%PDF-`` must be at offset 0 (no polyglots) and ``%%EOF`` near the end;
   - encrypted PDFs are refused (their objects cannot be inspected);
   - names are decoded (``/J#61vaScript`` is ``/JavaScript``) and refused when
     they carry active content: JavaScript, launch/submit/import actions,
     embedded files, rich media, XFA forms, remote go-to actions;
   - compressed object streams (``/Type /ObjStm``), where those names can hide,
     are inflated under a byte budget and inspected the same way; an object
     stream with any other filter is refused as uninspectable.
   ``/OpenAction`` alone is allowed: generators use it to set the first page and
   zoom, and every harmful action it could start is refused by its own name.
5. The stored name is ``<uuid4>.<ext of the detected type>``.

PDFs are also scanned by ClamAV when ``CLAMAV_HOST`` is set (:mod:`apps.core.malware`),
failing closed. Images are not scanned: only their re-encoded pixels are kept.
"""
from __future__ import annotations

import hashlib
import re
import uuid
import zlib
from dataclasses import dataclass

from django.core.files.base import ContentFile

from .images import CONTENT_TYPES as IMAGE_CONTENT_TYPES, ImageRejected, sanitize_image, sniff as sniff_image

PDF = 'application/pdf'
DOCUMENT_MAX_BYTES = 10 * 1024 * 1024           # 10 MB
PDF_INFLATE_BUDGET = 50 * 1024 * 1024           # total inflated bytes across object streams
_ALIASES = {'image/jpg': 'image/jpeg', 'image/pjpeg': 'image/jpeg', 'application/x-pdf': PDF}

# Names whose presence means active content. Matched after #xx decoding; names are case-sensitive.
FORBIDDEN_PDF_NAMES = frozenset({
    'JavaScript', 'JS', 'Launch', 'SubmitForm', 'ImportData', 'GoToR', 'GoToE',
    'EmbeddedFile', 'EmbeddedFiles', 'RichMedia', 'XFA',
})

_NAME = re.compile(rb'/([^\x00\t\n\x0c\r \x20/<>\[\]()%{}]+)')
_STREAM = re.compile(rb'stream\r?\n')
_HEX = re.compile(rb'#([0-9A-Fa-f]{2})')
_LENGTH = re.compile(rb'/Length\s+(\d+)(?!\s+\d+\s+R)')


class DocumentRejected(ValueError):
    """The upload is not an acceptable document (message is safe to show).

    ``reason`` is a short fixed label for the refusal metric (never user data).
    """

    def __init__(self, message: str, reason: str = 'invalid'):
        super().__init__(message)
        self.reason = reason


@dataclass
class CleanDocument:
    content: ContentFile          # .name = '<uuid>.<ext>'
    content_type: str             # detected, never the declared one
    size: int
    sha256: str

    @property
    def is_pdf(self) -> bool:
        return self.content_type == PDF

    @property
    def data(self) -> bytes:
        self.content.seek(0)
        return self.content.read()


def sniff_document(head: bytes) -> str | None:
    """Content type from the first bytes: a supported image type, PDF, or None."""
    if head.startswith(b'%PDF-'):
        return PDF
    fmt = sniff_image(head)
    return IMAGE_CONTENT_TYPES[fmt] if fmt else None


def _normalise(declared: str | None) -> str | None:
    if not declared:
        return None
    t = declared.split(';', 1)[0].strip().lower()
    return _ALIASES.get(t, t)


def _read(source, max_bytes: int) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        data = bytes(source)
    else:
        if hasattr(source, 'seek'):
            try:
                source.seek(0)
            except (OSError, ValueError):
                pass
        data = source.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise DocumentRejected(f'File too large (max {max_bytes // (1024 * 1024)} MB).', reason='too_large')
    if not data:
        raise DocumentRejected('Empty file.', reason='empty')
    return data


def _names(blob: bytes) -> set[str]:
    out = set()
    for m in _NAME.finditer(blob):
        raw = _HEX.sub(lambda h: bytes([int(h.group(1), 16)]), m.group(1))
        out.add(raw.decode('latin-1'))
    return out


def _split_streams(data: bytes):
    """Yield (dictionary text before the stream, stream body); the text outside bodies goes to ``outside``."""
    outside, streams, pos = [], [], 0
    for m in _STREAM.finditer(data):
        if m.start() < pos:
            continue
        end = data.find(b'endstream', m.end())
        if end < 0:
            break
        header_start = data.rfind(b'obj', pos, m.start())
        header = data[header_start if header_start >= 0 else pos:m.start()]
        outside.append(data[pos:m.end()])
        streams.append((header, data[m.end():end]))
        pos = end + len(b'endstream')
    outside.append(data[pos:])
    return b''.join(outside), streams


def _inflate(body: bytes, budget: int) -> bytes:
    d = zlib.decompressobj()
    try:
        out = d.decompress(body, budget + 1)
    except zlib.error:
        raise DocumentRejected('The PDF has a damaged compressed section.', reason='invalid_pdf') from None
    if len(out) > budget or d.unconsumed_tail:
        raise DocumentRejected('The PDF expands to too much data to check.', reason='uninspectable')
    return out


def check_pdf(data: bytes) -> None:
    """Raise :class:`DocumentRejected` unless ``data`` is a PDF without active content."""
    if not data.startswith(b'%PDF-'):
        raise DocumentRejected('The file is not a valid PDF.', reason='invalid_pdf')
    if b'%%EOF' not in data[-1024:]:
        raise DocumentRejected('The PDF is incomplete or has data appended after its end.', reason='invalid_pdf')
    outside, streams = _split_streams(data)
    names = _names(outside)
    if 'Encrypt' in names:
        raise DocumentRejected('Password-protected PDFs cannot be checked. Send an unprotected copy.', reason='encrypted')
    budget = PDF_INFLATE_BUDGET
    for header, body in streams:
        hnames = _names(header)
        m = _LENGTH.search(header)
        if m and int(m.group(1)) < len(body) - 2:      # a reader stopping at /Length parses the rest as objects
            names |= _names(body[int(m.group(1)):])
        if 'ObjStm' not in hnames:
            continue
        filters = hnames & {'FlateDecode', 'Fl', 'LZWDecode', 'LZW', 'ASCIIHexDecode', 'AHx',
                            'ASCII85Decode', 'A85', 'RunLengthDecode', 'RL', 'Crypt'}
        if filters and filters - {'FlateDecode', 'Fl'}:
            raise DocumentRejected('The PDF uses an encoding that cannot be checked.', reason='uninspectable')
        inner = _inflate(body, budget) if filters else body
        budget -= len(inner)
        names |= _names(inner)
    bad = names & FORBIDDEN_PDF_NAMES
    if bad:
        raise DocumentRejected('PDFs with scripts, attachments or embedded actions are not accepted.', reason='active_content')


def _scan(data: bytes) -> None:
    """ClamAV (owner decision 2026-11-30). Images need no scan: only re-encoded pixels are kept."""
    from . import malware
    try:
        found = malware.scan(data)
    except malware.ScannerUnavailable:
        raise DocumentRejected('Documents cannot be checked right now. Please try again later.', reason='scanner_unavailable') from None
    if found:
        raise DocumentRejected('The file was flagged as harmful and was not accepted.', reason='malware')


def sanitize_document(source, declared_type: str | None = None, *, max_bytes: int | None = None) -> CleanDocument:
    """Sniff, check and clean an uploaded document (bytes or a file object)."""
    try:
        return _sanitize(source, declared_type, max_bytes)
    except DocumentRejected as exc:
        from .metrics import documents_rejected_total
        documents_rejected_total.labels(reason=exc.reason).inc()
        raise


def _sanitize(source, declared_type, max_bytes) -> CleanDocument:
    max_bytes = max_bytes or DOCUMENT_MAX_BYTES
    data = _read(source, max_bytes)
    detected = sniff_document(data[:16])
    if detected is None:
        raise DocumentRejected('Unsupported file type. Use a PDF, JPEG, PNG or WebP.', reason='unsupported_type')
    declared = _normalise(declared_type)
    if declared and declared != detected:
        raise DocumentRejected('The file content does not match its declared type.', reason='type_mismatch')
    if detected == PDF:
        check_pdf(data)
        _scan(data)
        return CleanDocument(content=ContentFile(data, name=f'{uuid.uuid4().hex}.pdf'), content_type=PDF,
                             size=len(data), sha256=hashlib.sha256(data).hexdigest())
    try:
        img = sanitize_image(ContentFile(data), max_bytes=max_bytes)
    except ImageRejected as exc:
        raise DocumentRejected(str(exc), reason='bad_image') from None
    return CleanDocument(content=img.content, content_type=img.content_type, size=img.size, sha256=img.sha256)
