import uuid
from django.db import models

from apps.core.crypto import EncryptedTextField
from apps.organizations.sandbox import SandboxFollowsOrg
from django.conf import settings


class WhatsAppSession(SandboxFollowsOrg, models.Model):
    """
    Persistent record of WhatsApp conversations.
    Redis holds the live session; this table is the audit log.
    """

    class ConversationMode(models.TextChoices):
        AI_MANAGED    = 'AI_MANAGED',    'AI Managed'
        AGENT_MANAGED = 'AGENT_MANAGED', 'Agent Managed'
        BLOCKED       = 'BLOCKED',       'Blocked (AML)'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone        = models.CharField(max_length=20, db_index=True)
    user         = models.ForeignKey(
                       settings.AUTH_USER_MODEL,
                       on_delete=models.SET_NULL,
                       null=True, blank=True,
                       related_name='wa_sessions'
                   )
    state        = models.CharField(max_length=50, default='IDLE')
    context      = models.JSONField(default=dict, blank=True)
    message_count = models.PositiveIntegerField(default=0)
    started_at   = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(auto_now=True)
    organization = models.ForeignKey(
        'organizations.Organization',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='org_wa_sessions',
        db_index=True,
        help_text="Organization that owns this session's WhatsApp number",
    )
    conversation_mode = models.CharField(
        max_length=20,
        choices=ConversationMode.choices,
        default=ConversationMode.AI_MANAGED,
        db_index=True,
    )
    is_sandbox    = models.BooleanField(default=True, db_index=True)
    copilot_active = models.BooleanField(default=False)
    # FBG-016 / FBG-060: who controls the conversation, hand-off requests and the 24 h window
    controlled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='controlled_wa_sessions')
    control_started_at   = models.DateTimeField(null=True, blank=True)
    handoff_requested_at = models.DateTimeField(null=True, blank=True)
    handoff_reason       = models.CharField(max_length=40, blank=True, default='', db_default='')
    last_inbound_at      = models.DateTimeField(null=True, blank=True,
                                                help_text='Newest message from the person: opens the 24 h window')
    opted_out_at         = models.DateTimeField(null=True, blank=True,
                                                help_text='FBG-043: sent STOP; no alerts or marketing until START')

    class Meta:
        db_table = 'whatsapp_sessions'
        ordering = ['-last_message_at']

    # ADR-002 / T-1040: ``is_sandbox`` follows ``organization`` (SandboxFollowsOrg).

    def __str__(self):
        return f"WA Session: {self.phone} — {self.state}"


class WhatsAppMessage(models.Model):
    """Full message log for debugging and audit."""

    class Direction(models.TextChoices):
        INBOUND  = 'inbound',  'Inbound'
        OUTBOUND = 'outbound', 'Outbound'

    class MsgType(models.TextChoices):
        TEXT     = 'text',     'Text'
        AUDIO    = 'audio',    'Audio'
        IMAGE    = 'image',    'Image'
        DOCUMENT = 'document', 'Document'
        TEMPLATE = 'template', 'Template'

    id            = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session       = models.ForeignKey(WhatsAppSession, on_delete=models.CASCADE, related_name='messages')
    wa_message_id = models.CharField(max_length=100, unique=True)  # Meta's message ID
    direction     = models.CharField(max_length=10, choices=Direction.choices)
    msg_type      = models.CharField(max_length=20, choices=MsgType.choices, default=MsgType.TEXT)
    body          = models.TextField(blank=True)
    # WhatsApp media object ID — populated for audio, image, and document messages.
    # Use this ID with WhatsAppClient.download_media() for deferred/lazy media processing.
    media_id      = models.CharField(max_length=100, blank=True, db_index=True)
    media_url     = models.URLField(blank=True)
    raw_payload   = models.JSONField(default=dict)
    created_at    = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'whatsapp_messages'
        ordering = ['created_at']

    def __str__(self):
        return f"{self.direction} {self.msg_type} — {self.session.phone}"


class OrgWhatsAppConfig(models.Model):
    _SECRET_KEYS = frozenset({'access_token', 'app_secret', 'verify_token'})

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField(
        'organizations.Organization',
        on_delete=models.CASCADE,
        related_name='whatsapp_config',
    )
    phone_number_id   = models.CharField(max_length=50, blank=True, db_index=True,
                            help_text="Meta phone_number_id for this org's WA number")
    display_phone     = models.CharField(max_length=20, blank=True,
                            help_text="Human-readable E.164 phone number, e.g. +923001234567")
    access_token      = EncryptedTextField(blank=True,
                            help_text="Meta System User token — never returned by API")
    app_id            = models.CharField(max_length=50, blank=True,
                            help_text="Meta App ID")
    app_secret        = EncryptedTextField(blank=True,
                            help_text="Meta App Secret for HMAC-SHA256 webhook verification — never returned by API")
    verify_token      = EncryptedTextField(blank=True,
                            help_text="Custom webhook verify token — never returned by API")
    verify_token_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False,
                            help_text="HMAC blind index of verify_token for webhook lookup (ADR-008)")
    is_active         = models.BooleanField(default=False,
                            help_text="Enable/disable this integration")
    webhook_verified_at = models.DateTimeField(null=True, blank=True,
                            help_text="Set when Meta successfully verifies the webhook")
    ai_enabled        = models.BooleanField(default=True,
                            help_text="Toggle AI automation for this org's WhatsApp")
    auto_reply_enabled = models.BooleanField(default=True,
                            help_text="Toggle auto-replies")
    otp_template_name = models.CharField(max_length=100, blank=True,
                            help_text="Per-org OTP template name (overrides platform default)")
    waba_id           = models.CharField(max_length=50, blank=True,
                            help_text="Meta WhatsApp Business Account ID (used for template listing)")
    directory_keywords  = models.JSONField(
                              default=list, blank=True,
                              help_text='Keyword strings used in Meta Business Directory discovery',
                          )
    category_tags       = models.JSONField(
                              default=list, blank=True,
                              help_text='Meta WABA vertical tags e.g. ["REAL_ESTATE"]',
                          )
    localized_greeting  = models.TextField(
                              blank=True,
                              help_text='Greeting shown to directory-sourced users (max 256 chars)',
                          )
    support_hours       = models.JSONField(
                              default=dict, blank=True,
                              help_text='{"mon":{"open":"09:00","close":"18:00","closed":false},...}',
                          )
    meta_profile_synced_at = models.DateTimeField(
                                 null=True, blank=True,
                                 help_text='Timestamp of last successful Meta Graph API profile push',
                             )
    created_at        = models.DateTimeField(auto_now_add=True)
    updated_at        = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'org_whatsapp_configs'

    def save(self, *args, **kwargs):
        from apps.core.crypto import blind_index
        self.verify_token_hash = blind_index(self.verify_token)
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and 'verify_token' in update_fields:
            kwargs['update_fields'] = set(update_fields) | {'verify_token_hash'}
        super().save(*args, **kwargs)

    @classmethod
    def find_by_verify_token(cls, token: str, **filters):
        """Webhook lookup by verify token (encrypted column → blind index)."""
        from apps.core.crypto import blind_index
        if not token:
            return None
        return cls.objects.filter(verify_token_hash=blind_index(token), **filters).first()

    def __str__(self):
        return f"WA Config: {self.organization.name} ({self.display_phone or self.phone_number_id or 'unconfigured'})"


class CopilotRecommendation(models.Model):
    """Ephemeral AI recommendations surfaced to agents during live sessions."""

    class RecommendationType(models.TextChoices):
        INVENTORY_CARD = 'inventory_card', 'Inventory Card'
        DOC_LINK       = 'doc_link',       'Document Link'
        TAX_SHEET      = 'tax_sheet',      'Tax Sheet'
        AI_RESPONSE    = 'ai_response',    'AI Response'

    id                   = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session              = models.ForeignKey(
                               WhatsAppSession,
                               on_delete=models.CASCADE,
                               related_name='copilot_recommendations',
                           )
    recommendation_type  = models.CharField(max_length=20, choices=RecommendationType.choices)
    content              = models.JSONField()
    source_message_index = models.IntegerField(default=0)
    created_at           = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'copilot_recommendations'
        ordering = ['-created_at']

    def __str__(self):
        return f"Copilot[{self.recommendation_type}] session={self.session_id}"


class NeighbourhoodZone(models.Model):
    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
                       'organizations.Organization',
                       on_delete=models.CASCADE,
                       related_name='neighbourhood_zones',
                   )
    name         = models.CharField(max_length=200)
    centroid_lat = models.DecimalField(max_digits=9, decimal_places=6)
    centroid_lon = models.DecimalField(max_digits=9, decimal_places=6)
    radius_km    = models.DecimalField(max_digits=6, decimal_places=2, default=5.00)
    city         = models.CharField(max_length=100, help_text='City string for Tier-1 alignment')

    class Meta:
        db_table = 'whatsapp_neighbourhood_zones'

    def __str__(self):
        return f"{self.name} ({self.organization.name})"


class InboxReadMarker(models.Model):
    """
    FBG-005: how far one team member has read a WhatsApp conversation (unread counts are
    per person). Enquiry threads keep their own ``responder_read_at``.
    """
    id      = models.BigAutoField(primary_key=True)
    user    = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='inbox_markers')
    session = models.ForeignKey(WhatsAppSession, on_delete=models.CASCADE, related_name='read_markers')
    read_at = models.DateTimeField()

    class Meta:
        db_table = 'inbox_read_markers'
        constraints = [models.UniqueConstraint(fields=['user', 'session'], name='inbox_marker_user_session_unique')]
