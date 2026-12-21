"""
Confidential PDFs at Cloudinary: stored private, read through short-lived signed links (owner 2026-12-15,
QA-BE-017 follow-up).

Report PDFs, monthly reports, property-audit PDFs and the media clients send on WhatsApp used to be public at their URL for ever, and the
"report ready" message carried that URL. Now they are uploaded with ``type='authenticated'``: the stored
delivery URL opens nothing by itself. Whoever the API lets read the file gets ``signed_url()``, a
Cloudinary download link that stops working after ``ttl`` seconds.

The stored URL stays the file's identity (erasure deletes by it, ``apps.compliance.cloud_files``). A file
stored before this change (public ``/upload/`` URL) is served as it is. Trust certificates are not here:
their QR code must open for anyone.
"""
from __future__ import annotations

import time

from django.conf import settings

DELIVERY = 'authenticated'

IN_APP_TTL = 3600            # links listed in the app (the list refetches when the tab is used again)
REDIRECT_TTL = 300           # the API's own download endpoint redirects to one at once
SERVER_TTL = 300             # the server fetching the file itself
WHATSAPP_TTL = 30 * 86400    # a link sent in a message ("valid for 30 days")


def _creds() -> dict:
    conf = getattr(settings, 'CLOUDINARY_STORAGE', {}) or {}
    return {'cloud_name': conf.get('CLOUD_NAME'), 'api_key': conf.get('API_KEY'),
            'api_secret': conf.get('API_SECRET')}


def configured() -> bool:
    """Cloudinary credentials are set (production); without them files stay in the default storage."""
    c = _creds()
    return bool(c['cloud_name'] and c['api_key'] and c['api_secret'])


def upload_private(data, *, resource_type: str, public_id: str | None = None, folder: str | None = None,
                   overwrite: bool = True, **extra) -> str:
    """Upload a private file (image, video/audio or raw); returns its delivery URL (kept, never shown)."""
    import cloudinary.uploader
    options = {'resource_type': resource_type, 'type': DELIVERY, 'overwrite': overwrite, **extra, **_creds()}
    if public_id is not None:
        options['public_id'] = public_id
    if folder is not None:
        options['folder'] = folder
    return cloudinary.uploader.upload(data, **options)['secure_url']


def upload_pdf(data, *, public_id: str | None = None, folder: str | None = None, overwrite: bool = True) -> str:
    """Upload a PDF as a private raw file; returns its delivery URL (kept, never shown)."""
    extra = {'format': 'pdf'} if public_id is not None else {}
    return upload_private(data, resource_type='raw', public_id=public_id, folder=folder, overwrite=overwrite,
                          **extra)


def signed_url(url: str | None, ttl: int) -> str | None:
    """A link to the file valid for ``ttl`` seconds; a public (older) URL as it is; None for none."""
    if not url:
        return None
    from apps.compliance.cloud_files import locate
    target = locate(url)
    if target is None or target[1] != DELIVERY:
        return url
    resource_type, delivery, public_id = target
    fmt = ''
    if resource_type != 'raw':                  # image / video ids have no extension: it is the format
        stem, dot, ext = public_id.rpartition('.')
        if dot and '/' not in ext:
            public_id, fmt = stem, ext
    from cloudinary.utils import private_download_url
    return private_download_url(public_id, fmt, resource_type=resource_type, type=delivery,
                                expires_at=int(time.time()) + ttl, **_creds())
