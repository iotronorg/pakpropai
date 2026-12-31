import logging
import requests
from datetime import timedelta
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

WA_API_URL = settings.WA_API_URL
_24H = timedelta(hours=24)


_ANY = object()


def is_within_24h_window(phone: str, org_id=_ANY) -> bool:
    """
    Returns True if the user sent an inbound message in the last 24 hours.
    WhatsApp only allows free-form outbound messages within this window.

    The window belongs to one business number: ``org_id`` is the sending organization's id
    (``None``: the platform number). Left out, any of the person's chats counts.
    """
    from .models import WhatsAppSession
    normalized = phone.lstrip('+')
    try:
        sessions = WhatsAppSession.objects.filter(phone=normalized)
        if org_id is not _ANY:
            sessions = sessions.filter(organization_id=org_id)
        session = sessions.order_by('-last_message_at').first()
        if not session:
            return False
        cutoff = timezone.now() - _24H
        from .history import session_log         # T-3100b: both logs
        return session_log(session).filter(direction='inbound', created_at__gte=cutoff).exists()
    except Exception:
        return False


def _wa_token() -> str:
    from apps.config.services import SystemConfigService
    return SystemConfigService.get('wa_access_token')


def _wa_phone_id() -> str:
    from apps.config.services import SystemConfigService
    return SystemConfigService.get('wa_phone_number_id')


class WhatsAppSendFailed(RuntimeError):
    """The Cloud API did not accept the message (transient for the outbox: it retries)."""


def _log_meta_error(r) -> None:
    """Meta's own reason for a refusal (code, subcode, message, details): never the token or the body sent."""
    try:
        err = (r.json() or {}).get('error') or {}
    except ValueError:
        err = {}
    logger.warning('whatsapp.api_refused status=%s code=%s subcode=%s type=%s message=%r details=%r',
                   getattr(r, 'status_code', None), err.get('code'), err.get('error_subcode'), err.get('type'),
                   str(err.get('message') or '')[:300],
                   str((err.get('error_data') or {}).get('details') or '')[:300])


def _post_checked(url: str, headers: dict, payload: dict) -> dict:
    """POST to the Cloud API, counting failures by status (an expired token shows as 401)."""
    from apps.core.metrics import whatsapp_api_error
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=10)
    except requests.RequestException:
        whatsapp_api_error(None)
        raise
    status = getattr(r, 'status_code', None)
    if isinstance(status, int) and status >= 400:
        whatsapp_api_error(status)
        _log_meta_error(r)
    r.raise_for_status()
    return r.json()


class OrgWhatsAppNotConfigured(RuntimeError):
    """The organization has no active WhatsApp number of its own, so nothing is sent for it.

    Organizations only ever send from their own number: the platform number is never used
    in their place. Permanent: retrying does not help until the organization connects one.
    """
    code = 'whatsapp.not_configured'
    message = "Your organization hasn't connected its own WhatsApp number yet."


def _org_config(org):
    """The organization's active, complete WhatsApp configuration, or None."""
    from .models import OrgWhatsAppConfig
    try:
        cfg = org.whatsapp_config
    except OrgWhatsAppConfig.DoesNotExist:
        return None
    return cfg if cfg.is_active and cfg.access_token and cfg.phone_number_id else None


def org_can_send(org) -> bool:
    """True when messages for ``org`` can go out: the platform (None) or an organization with its own number."""
    return org is None or _org_config(org) is not None


def get_wa_client(org=None) -> 'WhatsAppClient':
    """
    The client to send with.

    ``org=None``: the platform number (login codes, user notifications, chats on the platform
    number). An organization: its own number only. An organization without an active, complete
    configuration raises :class:`OrgWhatsAppNotConfigured`; it never falls back to the platform number.
    """
    if org is None:
        return WhatsAppClient(_wa_token(), _wa_phone_id())
    cfg = _org_config(org)
    if cfg is None:
        raise OrgWhatsAppNotConfigured(OrgWhatsAppNotConfigured.message)
    return WhatsAppClient(cfg.access_token, cfg.phone_number_id, org_id=str(org.id))


class WhatsAppClient:

    def __init__(self, access_token: str, phone_number_id: str, org_id: str | None = None):
        self._access_token    = access_token
        self._phone_number_id = phone_number_id
        self._org_id          = org_id or 'global'

    def _window_org(self):
        """The organization whose number this client sends from (None: the platform's)."""
        return None if self._org_id == 'global' else self._org_id

    def _headers(self) -> dict:
        return {
            'Authorization': f'Bearer {self._access_token}',
            'Content-Type':  'application/json',
        }

    def _phone_url(self) -> str:
        return f"{WA_API_URL}/{self._phone_number_id}/messages"

    def send_text(self, phone: str, body: str, skip_window_check: bool = False,
                  buffer_on_failure: bool = True) -> dict:
        """
        Send a free-form text message.
        Raises ValueError if the 24-hour customer-service window has closed
        (unless skip_window_check=True, which is only for template-triggered flows).

        On failure (or an open circuit) the message is put in ``MetaLocalBuffer`` and
        ``{}`` is returned. Callers that retry on their own — the outbox — pass
        ``buffer_on_failure=False`` and get :class:`WhatsAppSendFailed` instead, so a
        message is never reported sent when it was only buffered (KI-113).
        """
        if not skip_window_check and not is_within_24h_window(phone, self._window_org()):
            raise ValueError(
                f"Cannot send free-form message to {phone}: outside 24-hour WhatsApp window. "
                "Use send_template() with a pre-approved template instead."
            )
        from .inbound_resilience import mark_side_effect
        mark_side_effect()  # T-1020: a retry after this point could duplicate the reply
        to = phone.lstrip('+')
        payload = {
            'messaging_product': 'whatsapp',
            'recipient_type':    'individual',
            'to':                to,
            'type':              'text',
            'text':              {'preview_url': False, 'body': body[:4096]},
        }
        from apps.resilience.resilience_engine import meta_cloud_api_circuit
        from apps.resilience.fallbacks import MetaLocalBuffer
        _org_id, _phone, _body = self._org_id, phone, body

        def _do_post():
            return _post_checked(self._phone_url(), self._headers(), payload)

        def _buffer():
            if not buffer_on_failure:
                raise WhatsAppSendFailed('WhatsApp send failed or circuit open')
            MetaLocalBuffer.buffer_message(_org_id, _phone, _body)
            return {}

        return meta_cloud_api_circuit.call(_do_post, fallback_fn=_buffer)

    def send_otp(self, phone: str, code: str, buffer_on_failure: bool = True) -> dict:
        """
        Send OTP via a pre-approved Meta template when configured; otherwise
        falls back to free-form text (bypassing the 24h window check).
        """
        from apps.config.services import SystemConfigService
        template_name    = SystemConfigService.get('wa_otp_template_name')
        default_placeholder = 'otp_verification'
        if template_name and template_name != default_placeholder:
            # Meta authentication templates need the code twice: in the body and in the
            # copy-code button, which is sent as sub_type "url" with a string index.
            parameters = [{'type': 'text', 'text': code}]
            components = [
                {'type': 'body', 'parameters': parameters},
                {'type': 'button', 'sub_type': 'url', 'index': '0', 'parameters': parameters},
            ]
            return self.send_template(phone, template_name, components=components)
        body = f"Your RealTron AI verification code is: *{code}*\n\nExpires in 5 minutes. Do not share."
        return self.send_text(phone, body, skip_window_check=True, buffer_on_failure=buffer_on_failure)

    # ── FBG-012 / FBG-013: images and interactive messages ──────────────────
    def _send_checked(self, phone: str, payload: dict, *, window: bool = True) -> dict:
        """
        POST one message through the circuit breaker; raises :class:`WhatsAppSendFailed` when
        WhatsApp does not accept it and ``ValueError`` outside the 24 h window.
        """
        if window and not is_within_24h_window(phone, self._window_org()):
            raise ValueError(f'Cannot send to {phone}: outside the 24-hour WhatsApp window.')
        from .inbound_resilience import mark_side_effect
        mark_side_effect()
        body = {'messaging_product': 'whatsapp', 'recipient_type': 'individual', 'to': phone.lstrip('+'),
                **payload}
        from apps.resilience.resilience_engine import meta_cloud_api_circuit

        def _do_post():
            return _post_checked(self._phone_url(), self._headers(), body)

        def _fail():
            raise WhatsAppSendFailed('WhatsApp send failed or circuit open')
        return meta_cloud_api_circuit.call(_do_post, fallback_fn=_fail)

    def send_image(self, phone: str, *, link: str = '', media_id: str = '', caption: str = '',
                   window: bool = True) -> dict:
        """An image by public URL or uploaded media id, with an optional caption (≤ 1024)."""
        if not (link or media_id):
            raise ValueError('An image link or media id is required.')
        image = {'id': media_id} if media_id else {'link': link}
        if caption:
            image['caption'] = caption[:1024]
        return self._send_checked(phone, {'type': 'image', 'image': image}, window=window)

    def send_interactive_buttons(self, phone: str, body: str, buttons: list[tuple[str, str]], *,
                                 header: str = '', footer: str = '', window: bool = True) -> dict:
        """Up to 3 reply buttons ``[(id, title≤20)]``; the reply comes back as ``button_reply``."""
        buttons = list(buttons)[:3]
        interactive = {'type': 'button', 'body': {'text': body[:1024]},
                       'action': {'buttons': [{'type': 'reply', 'reply': {'id': str(i)[:256], 'title': str(t)[:20]}}
                                              for i, t in buttons]}}
        if header:
            interactive['header'] = {'type': 'text', 'text': header[:60]}
        if footer:
            interactive['footer'] = {'text': footer[:60]}
        return self._send_checked(phone, {'type': 'interactive', 'interactive': interactive}, window=window)

    def send_interactive_list(self, phone: str, body: str, button: str, rows: list[dict], *,
                              section_title: str = '', window: bool = True) -> dict:
        """A list of up to 10 rows ``{id, title≤24, description≤72}``; the reply comes back as ``list_reply``."""
        items = [{'id': str(r['id'])[:200], 'title': str(r['title'])[:24],
                  **({'description': str(r['description'])[:72]} if r.get('description') else {})}
                 for r in list(rows)[:10]]
        interactive = {'type': 'list', 'body': {'text': body[:4096]},
                       'action': {'button': button[:20], 'sections': [{'title': (section_title or button)[:24],
                                                                       'rows': items}]}}
        return self._send_checked(phone, {'type': 'interactive', 'interactive': interactive}, window=window)

    def send_cta_url(self, phone: str, body: str, label: str, url: str, *, window: bool = True) -> dict:
        """One call-to-action button that opens ``url``."""
        interactive = {'type': 'cta_url', 'body': {'text': body[:1024]},
                       'action': {'name': 'cta_url', 'parameters': {'display_text': label[:20], 'url': url}}}
        return self._send_checked(phone, {'type': 'interactive', 'interactive': interactive}, window=window)

    def send_template(self, phone: str, template_name: str, language: str = 'en_US',
                      components: list = None) -> dict:
        to = phone.lstrip('+')
        payload = {
            'messaging_product': 'whatsapp',
            'to':                to,
            'type':              'template',
            'template': {
                'name':       template_name,
                'language':   {'code': language},
                'components': components or [],
            },
        }
        from .inbound_resilience import mark_side_effect
        mark_side_effect()  # T-1020: a retry after this point could duplicate the reply
        return _post_checked(self._phone_url(), self._headers(), payload)

    def mark_read(self, message_id: str) -> None:
        """Send a read receipt (shows blue ticks to sender). Never blocks processing."""
        try:
            requests.post(
                self._phone_url(),
                headers=self._headers(),
                json={
                    'messaging_product': 'whatsapp',
                    'status':     'read',
                    'message_id': message_id,
                },
                timeout=5,
            )
        except Exception:
            pass

    def download_media(self, media_id: str) -> bytes:
        """Download media bytes from WhatsApp CDN using this client's access token."""
        info = requests.get(
            f"{WA_API_URL}/{media_id}",
            headers={'Authorization': f'Bearer {self._access_token}'},
            timeout=10,
        )
        info.raise_for_status()
        media_url = info.json()['url']
        media = requests.get(
            media_url,
            headers={'Authorization': f'Bearer {self._access_token}'},
            timeout=30,
        )
        media.raise_for_status()
        return media.content

    def upload_media(self, pdf_bytes: bytes, filename: str) -> str:
        """
        Upload a PDF to the WhatsApp media library via multipart/form-data.
        Returns the media_id string. Raises requests.HTTPError on non-2xx.
        """
        url = f"{WA_API_URL}/{self._phone_number_id}/media"
        r = requests.post(
            url,
            headers={'Authorization': f'Bearer {self._access_token}'},
            files={'file': (filename, pdf_bytes, 'application/pdf')},
            data={'messaging_product': 'whatsapp', 'type': 'application/pdf'},
            timeout=30,
        )
        r.raise_for_status()
        return r.json()['id']

    def send_document(
        self,
        phone: str,
        media_id: str,
        filename: str = 'Property_Audit_Report.pdf',
        caption: str = '',
    ) -> dict:
        """
        Send a document (by media_id) to a WhatsApp user.
        Raises ValueError if outside 24-hour window.
        Raises requests.HTTPError on API error.
        """
        if not is_within_24h_window(phone, self._window_org()):
            raise ValueError(
                f"Cannot send document to {phone}: outside 24-hour WhatsApp window."
            )
        from .inbound_resilience import mark_side_effect
        mark_side_effect()  # T-1020: a retry after this point could duplicate the reply
        to = phone.lstrip('+')
        payload = {
            'messaging_product': 'whatsapp',
            'recipient_type':    'individual',
            'to':                to,
            'type':              'document',
            'document': {
                'id':       media_id,
                'filename': filename,
                'caption':  caption[:1024],
            },
        }
        from apps.resilience.resilience_engine import meta_cloud_api_circuit
        from apps.resilience.fallbacks import MetaLocalBuffer
        _org_id, _phone = self._org_id, phone

        def _do_post():
            r = requests.post(self._phone_url(), headers=self._headers(), json=payload, timeout=10)
            r.raise_for_status()
            return r.json()

        def _buffer():
            MetaLocalBuffer.buffer_message(_org_id, _phone, f'[DOC] {filename}: {caption}', kind='document')
            return {}

        return meta_cloud_api_circuit.call(_do_post, fallback_fn=_buffer)
