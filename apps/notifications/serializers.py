from rest_framework import serializers
from .models import Notification, UserNotificationPreference


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model  = Notification
        fields = ('id', 'channel', 'title', 'message', 'status', 'is_read', 'created_at', 'sent_at',
                  'event', 'path', 'entity', 'organization_id')
        read_only_fields = fields

    entity = serializers.SerializerMethodField()
    organization_id = serializers.UUIDField(read_only=True, allow_null=True)

    def get_entity(self, n) -> dict | None:
        """FBG-007: ``{type, id}`` of the object the notification is about, when known."""
        return {'type': n.entity_type, 'id': n.entity_id} if n.entity_type and n.entity_id else None


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model  = UserNotificationPreference
        fields = (
            'whatsapp_enabled', 'sms_enabled', 'email_enabled', 'push_enabled',
            'lead_updates', 'appointment_reminders', 'deal_updates',
            'report_ready', 'saved_searches', 'marketing', 'updated_at',
        )
        read_only_fields = ('updated_at',)
