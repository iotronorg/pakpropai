import uuid
from django.db import models
from django.conf import settings


class Notification(models.Model):

    class Channel(models.TextChoices):
        WHATSAPP = 'whatsapp', 'WhatsApp'
        SMS      = 'sms',      'SMS'
        EMAIL    = 'email',    'Email'

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        SENT      = 'sent',      'Sent'
        FAILED    = 'failed',    'Failed'
        DELIVERED = 'delivered', 'Delivered'

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user       = models.ForeignKey(
                     settings.AUTH_USER_MODEL,
                     on_delete=models.CASCADE,
                     related_name='notifications'
                 )
    channel    = models.CharField(max_length=20, choices=Channel.choices, default=Channel.WHATSAPP)
    title      = models.CharField(max_length=200, blank=True)
    # What caused it, e.g. ``enquiry.new`` — used to measure delivery (ADR-050).
    event      = models.CharField(max_length=40, blank=True, default='', db_default='')
    message    = models.TextField()
    # FBG-007: what a click opens, and the organization it belongs to
    path        = models.CharField(max_length=300, blank=True, default='', db_default='')
    entity_type = models.CharField(max_length=30, blank=True, default='', db_default='')
    entity_id   = models.CharField(max_length=64, blank=True, default='', db_default='')
    organization = models.ForeignKey('organizations.Organization', on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name='+')
    status     = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    is_read    = models.BooleanField(default=False, db_index=True)
    wa_message_id = models.CharField(max_length=100, blank=True)
    error      = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at    = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at']
        indexes  = [models.Index(fields=['event', 'created_at'], name='notification_event_idx',
                                 condition=~models.Q(event=''))]

    def __str__(self):
        return f"{self.channel} to {self.user.phone} — {self.status}"


class UserNotificationPreference(models.Model):
    """Per-user opt-in/opt-out for notification channels and event types."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notification_preferences',
    )

    # Channel opt-outs
    whatsapp_enabled = models.BooleanField(default=True)
    sms_enabled      = models.BooleanField(default=True)
    email_enabled    = models.BooleanField(default=True)
    push_enabled     = models.BooleanField(default=True, db_default=True)    # T-4100 (FCM)

    # Event type opt-outs
    lead_updates          = models.BooleanField(default=True, help_text='Lead status and assignment changes')
    appointment_reminders = models.BooleanField(default=True, help_text='Upcoming visit reminders')
    deal_updates          = models.BooleanField(default=True, help_text='Deal lock and escrow notifications')
    report_ready          = models.BooleanField(default=True, help_text='Report generation completed')
    saved_searches        = models.BooleanField(default=True, db_default=True, help_text='New matches for saved searches')
    marketing             = models.BooleanField(default=False, help_text='Promotional and marketing messages')

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_notification_preferences'

    def __str__(self):
        return f"NotificationPrefs for {self.user.phone}"


class PushDevice(models.Model):
    """An app install that receives FCM push messages (T-4100; owner 2026-11-30: FCM)."""
    class Platform(models.TextChoices):
        ANDROID = 'android', 'Android'
        IOS     = 'ios',     'iOS'
        WEB     = 'web',     'Web'

    id           = models.BigAutoField(primary_key=True)
    user         = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='push_devices')
    token        = models.CharField(max_length=512, unique=True)
    platform     = models.CharField(max_length=10, choices=Platform.choices)
    is_active    = models.BooleanField(default=True)
    created_at   = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'notification_push_devices'
        indexes = [models.Index(fields=['user', 'is_active'], name='push_device_user_idx')]

    def __str__(self):
        return f'{self.platform} device of {self.user_id}'

