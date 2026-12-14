from rest_framework import serializers
from apps.security.models import ApiSecurityEvent


class ApiSecurityEventSerializer(serializers.ModelSerializer):
    # Shows an ``AuditEvent`` mirrored from this model in the model's shape (KI-123).
    severity_display   = serializers.CharField(source='get_severity_display',   read_only=True)
    event_type_display = serializers.CharField(source='get_event_type_display', read_only=True)

    class Meta:
        model  = ApiSecurityEvent
        fields = [
            'id', 'event_type', 'event_type_display', 'severity', 'severity_display',
            'ip_address', 'user_id', 'organization_id', 'endpoint', 'http_method',
            'threat_detail', 'request_id', 'record_hash', 'created_at',
        ]
        read_only_fields = fields

    def to_representation(self, e):
        personal = e.personal
        return super().to_representation(ApiSecurityEvent(
            id=e.meta['legacy_id'], event_type=e.action.removeprefix('security.'), severity=e.meta['severity'],
            ip_address=personal.get('ip'), user_id=e.actor_id, organization_id=e.organization_id,
            endpoint=personal.get('endpoint', ''), http_method=personal.get('method', ''),
            threat_detail=personal.get('detail', ''), request_id=personal.get('request_id', ''),
            record_hash=e.record_hash, created_at=e.at))
