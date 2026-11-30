from rest_framework import serializers

# Allowed MIME types and max sizes (bytes) for each upload context
PHOTO_ALLOWED_TYPES = {'image/jpeg', 'image/png', 'image/webp'}
PHOTO_MAX_BYTES = 5 * 1024 * 1024  # 5 MB

DOCUMENT_ALLOWED_TYPES = {
    'image/jpeg', 'image/png', 'image/webp',
    'application/pdf',
}
DOCUMENT_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


def validate_uploaded_file(file, allowed_types: set, max_bytes: int, field_name: str = 'file'):
    """
    Validate an uploaded InMemoryUploadedFile / TemporaryUploadedFile.
    Raises serializers.ValidationError on failure.
    """
    if file.content_type not in allowed_types:
        raise serializers.ValidationError({
            field_name: (
                f"Unsupported file type '{file.content_type}'. "
                f"Allowed: {', '.join(sorted(allowed_types))}."
            )
        })
    if file.size > max_bytes:
        raise serializers.ValidationError({
            field_name: (
                f"File too large ({file.size / (1024 * 1024):.1f} MB). "
                f"Maximum allowed: {max_bytes // (1024 * 1024)} MB."
            )
        })
    return file


def validate_photo(file):
    return validate_uploaded_file(
        file, PHOTO_ALLOWED_TYPES, PHOTO_MAX_BYTES, field_name='profile_photo'
    )


def validate_document(file, field_name: str = 'document'):
    """
    Check a verification document upload and return its cleaned copy
    (:class:`apps.core.documents.CleanDocument`, KI-058). The declared type and
    size are checked first, then the bytes: the sniffed type must match the
    declared one, images are re-encoded, PDFs with active content are refused.
    Store ``result.content``, never the original upload.
    """
    from .documents import DocumentRejected, sanitize_document
    validate_uploaded_file(file, DOCUMENT_ALLOWED_TYPES, DOCUMENT_MAX_BYTES, field_name=field_name)
    try:
        return sanitize_document(file, file.content_type, max_bytes=DOCUMENT_MAX_BYTES)
    except DocumentRejected as exc:
        raise serializers.ValidationError({field_name: str(exc)}) from None
