"""
AuditMediaGateway — tenant-isolated Cloudinary storage, Meta media upload,
WhatsApp document dispatch, and Cloudinary-link fallback.
"""
import io
import logging
import uuid

logger = logging.getLogger(__name__)


class AuditMediaGateway:

    @classmethod
    def upload_to_cloudinary(cls, pdf_bytes: bytes, audit_id: int, org_id: str) -> str:
        """
        Upload PDF to Cloudinary under an unguessable tenant-keyed path.
        Path: audits/{org_id}/{uuid4}/{audit_id}.pdf
        Returns the secure CDN URL.
        """
        from apps.core.private_files import upload_pdf          # private, signed links (owner 2026-12-15)
        return upload_pdf(io.BytesIO(pdf_bytes), folder=f"audits/{org_id}/{uuid.uuid4().hex}",
                          public_id=f"audit_{audit_id}", overwrite=False)

    @classmethod
    def register_with_meta(cls, pdf_bytes: bytes, filename: str, org) -> str:
        """
        Upload PDF binary to the WhatsApp Cloud API media endpoint.
        Returns the document_id (media_id) assigned by Meta.
        Raises requests.HTTPError on non-2xx.
        """
        from apps.whatsapp.client import get_wa_client
        client = get_wa_client(org)
        return client.upload_media(pdf_bytes, filename=filename)

    @classmethod
    def dispatch_to_chat(
        cls, phone: str, media_id: str, filename: str, org, caption: str = ''
    ) -> dict:
        """
        Send the uploaded document to the user's WhatsApp chat.
        Returns the Meta API response dict.
        Raises ValueError (outside 24h window) or requests.HTTPError on failure.
        """
        from apps.whatsapp.client import get_wa_client
        client = get_wa_client(org)
        return client.send_document(phone, media_id, filename=filename, caption=caption)

    @classmethod
    def send_fallback_link(cls, phone: str, cloudinary_url: str, org) -> None:
        """
        Send the Cloudinary download URL as a free-form text message.
        Logs (but does not re-raise) if the text send also fails.
        """
        from apps.whatsapp.client import OrgWhatsAppNotConfigured, get_wa_client
        try:
            client = get_wa_client(org)
        except OrgWhatsAppNotConfigured:
            logger.warning('Audit fallback link not sent: organization %s has no WhatsApp number', org.pk)
            return
        from apps.core.private_files import WHATSAPP_TTL, signed_url
        body = (
            "Your property audit report is ready.\n\n"
            f"Download here: {signed_url(cloudinary_url, WHATSAPP_TTL)}\n\n"
            "_Link is valid for 30 days._"                   # true since 2026-12-15: the signed link expires
        )
        try:
            client.send_text(phone, body, skip_window_check=True)
        except Exception as exc:
            logger.error("Fallback link send failed to %s: %s", phone, exc)
