from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


def _field(request, name) -> str:
    """A text field of the request body, or ''. Throttles run before validation: the body may be a list."""
    data = request.data
    value = data.get(name) if hasattr(data, 'get') else None
    return value.strip() if isinstance(value, str) else ''


def otp_phone(request) -> str:
    """
    The phone number as the OTP serializers normalise it (QA-BE-001): spaces, dashes and a missing '+'
    must not give the same number a fresh limit.
    """
    phone = _field(request, 'phone').replace(' ', '').replace('-', '')
    if phone and not phone.startswith('+'):
        phone = '+' + phone
    return phone


def _otp_channel(request, view) -> str:
    """Emailed codes count separately, so a person who used up the WhatsApp tries can still fall back."""
    return ':email' if getattr(view, 'email_codes', False) and _field(request, 'channel') == 'email' else ''


class HealthThrottle(AnonRateThrottle):
    """QA-BE-044: /health/ has its own per-address limit (load balancer and container probes share an address and
    poll often; the 30/min anonymous limit marked a healthy instance down) and fails open when the cache is
    unreachable, so the endpoint can report that Redis is down (503) instead of crashing in the throttle (500)."""
    scope = 'health'

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:   # Redis down: the health check itself is what must answer
            return True


class OtpSendThrottle(AnonRateThrottle):
    scope = 'otp_send'

    def get_cache_key(self, request, view):
        phone = otp_phone(request)
        if phone:
            return f'throttle_otp_{phone}{_otp_channel(request, view)}'
        return super().get_cache_key(request, view)


class OtpDailyThrottle(AnonRateThrottle):
    """Hard cap: 10 OTP requests per phone number per day."""
    scope = 'otp_daily'

    def get_cache_key(self, request, view):
        phone = otp_phone(request)
        if phone:
            return f'throttle_otp_daily_{phone}{_otp_channel(request, view)}'
        return super().get_cache_key(request, view)


class LoginAccountThrottle(AnonRateThrottle):
    """FBG-089: password sign-in attempts per account identifier (phone or e-mail), not per network."""
    scope = 'login_account'

    def get_cache_key(self, request, view):
        ident = _field(request, 'identifier').lower()
        if not ident:
            return super().get_cache_key(request, view)
        import hashlib
        return f'throttle_login_{hashlib.sha256(ident.encode()).hexdigest()[:32]}'


class LoginIPThrottle(AnonRateThrottle):
    """FBG-089: a higher cap per IP address, so one office (shared NAT) can sign in on the same morning."""
    scope = 'login_ip'


class AiQueryThrottle(UserRateThrottle):
    scope = 'ai_query'


class FraudCheckThrottle(UserRateThrottle):
    scope = 'fraud_check'


# ── Role-aware throttles (admins bypass, agents/developers are rate-limited) ──

class RoleAwareUserThrottle(UserRateThrottle):
    """
    Base throttle that exempts admins entirely.
    Admins operate the platform and must not be locked out by their own tooling.
    All other authenticated roles are subject to the configured rate.
    """
    def get_cache_key(self, request, view):
        user = request.user
        if user and user.is_authenticated and getattr(user, 'role', '') == 'admin':
            return None  # returning None disables throttling for this request
        return super().get_cache_key(request, view)


class PropertySearchThrottle(RoleAwareUserThrottle):
    """30 searches/min — prevents hammering DB + scraper trigger spam."""
    scope = 'property_search'


class ReportGenerateThrottle(RoleAwareUserThrottle):
    """5 reports/hour — each report runs AI + Celery + PDF generation.
    FBG-143: CSV exports (no AI) count separately, under ``report_export``."""
    scope = 'report_generate'
    EXPORT_TYPES = ('leads_csv', 'listings_csv')

    def allow_request(self, request, view):
        data = request.data if isinstance(getattr(request, 'data', None), dict) else {}
        if data.get('report_type') in self.EXPORT_TYPES:
            self.scope = 'report_export'
            self.rate = self.get_rate()
            self.num_requests, self.duration = self.parse_rate(self.rate)
        return super().allow_request(request, view)


class BulkOperationThrottle(RoleAwareUserThrottle):
    """10 bulk ops/min — bulk assign/reject touch many rows at once."""
    scope = 'bulk_operation'


class KnowledgeUploadThrottle(RoleAwareUserThrottle):
    """T-4040d: org knowledge uploads (each one embeds its passages)."""
    scope = 'knowledge_upload'


class AIProviderThrottle(RoleAwareUserThrottle):
    """ADR-115: saving, testing and listing models call the provider (and an address the user typed)."""
    scope = 'ai_provider'


class ScorePropertyThrottle(RoleAwareUserThrottle):
    """15 rescores/min — each rescore queues an AI Celery task."""
    scope = 'score_property'


class WhatsAppWebhookThrottle(AnonRateThrottle):
    """
    Per-IP throttle on the WhatsApp inbound webhook.
    Limits DoS amplification and runaway Gemini API costs from spoofed traffic.
    Signature verification is the primary guard; this is a cost-cap backstop.
    """
    scope = 'whatsapp_webhook'

    def get_cache_key(self, request, view):
        # Key by the phone_number_id in the payload so legitimate high-volume
        # orgs on separate numbers don't share a bucket.
        try:
            import json
            body    = json.loads(request.body.decode())
            pn_id   = (
                body.get('entry', [{}])[0]
                    .get('changes', [{}])[0]
                    .get('value', {})
                    .get('metadata', {})
                    .get('phone_number_id', '')
            )
            if pn_id:
                return f'throttle_wa_webhook_{pn_id}'
        except Exception:
            pass
        return super().get_cache_key(request, view)
