import logging

from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import ApiError
from apps.core.outbound import is_public_url
from apps.core.permissions import IsOrgAdmin, PlatformSystem
from apps.inventory.models import (
    ExternalPlatformConnection,
    SyncConflictAlert,
    WebhookDeliveryRecord,
)

from . import openapi as API

logger = logging.getLogger(__name__)

_SECRET_MASK = '••••••'


# ── Serializers ────────────────────────────────────────────────────────────────

class ExternalPlatformConnectionSerializer(serializers.ModelSerializer):

    class Meta:
        model  = ExternalPlatformConnection
        fields = [
            'id', 'platform', 'api_key', 'api_secret', 'base_url',
            'is_active', 'sync_direction', 'conflict_resolution',
            'last_synced_at', 'sync_status', 'error_detail', 'field_mappings', 'created_at',
        ]
        read_only_fields = ['id', 'last_synced_at', 'sync_status', 'created_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.api_key:
            data['api_key'] = _SECRET_MASK
        if instance.api_secret:
            data['api_secret'] = _SECRET_MASK
        return data

    def validate_base_url(self, value):
        # KI-161: our servers call this address.
        if value and not is_public_url(value):
            raise serializers.ValidationError('Use a public web address.', code='not_public')
        return value

    def update(self, instance, validated_data):
        if validated_data.get('api_key') == _SECRET_MASK:
            validated_data.pop('api_key')
        if validated_data.get('api_secret') == _SECRET_MASK:
            validated_data.pop('api_secret')
        return super().update(instance, validated_data)


class SyncConflictAlertSerializer(serializers.ModelSerializer):

    class Meta:
        model  = SyncConflictAlert
        fields = [
            'id', 'org', 'connection', 'property', 'external_delta', 'internal_state',
            'resolution', 'created_at', 'resolved_at', 'resolved_by',
        ]
        read_only_fields = ['id', 'org', 'connection', 'property', 'external_delta',
                            'internal_state', 'created_at']


class WebhookDeliveryRecordSerializer(serializers.ModelSerializer):

    class Meta:
        model  = WebhookDeliveryRecord
        fields = [
            'id', 'event_type', 'payload', 'status',
            'attempt_count', 'delivered_at', 'error_detail', 'created_at',
        ]
        read_only_fields = fields


# ── Views ──────────────────────────────────────────────────────────────────────

class _IsOrgAdminOrAdmin(IsOrgAdmin):
    """``owner``/``org_admin`` of the active organization, or a super or ops admin (KI-160)."""
    def has_permission(self, request, view):
        if request.user.role == 'admin':
            return PlatformSystem().has_permission(request, view)
        return super().has_permission(request, view)

    def has_object_permission(self, request, view, obj):
        if request.user.role == 'admin':
            return PlatformSystem().has_permission(request, view)
        user_org = _get_org(request.user)
        if user_org is None:
            return False
        obj_org = getattr(obj, 'org', None) or getattr(obj, 'org_id', None)
        if obj_org is None:
            return False
        org_id = obj_org.id if hasattr(obj_org, 'id') else obj_org
        return str(org_id) == str(user_org.id)


def _get_org(user):
    from apps.core.permissions import get_admin_org
    return get_admin_org(user)


class ExternalPlatformConnectionViewSet(viewsets.ModelViewSet):
    serializer_class   = ExternalPlatformConnectionSerializer
    permission_classes = [IsAuthenticated, _IsOrgAdminOrAdmin]

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):     # schema generation (T-1091)
            return ExternalPlatformConnection.objects.none()
        user = self.request.user
        if user.role == 'admin':
            return ExternalPlatformConnection.objects.select_related('org').all()
        org = _get_org(user)
        if not org:
            return ExternalPlatformConnection.objects.none()
        return ExternalPlatformConnection.objects.filter(org=org)

    def perform_create(self, serializer):
        org = _get_org(self.request.user)
        if org is None:                                   # a platform admin: connections belong to an organization
            raise ApiError('Only the organization can add a connection.', 'inventory.organization_required', 400)
        serializer.save(org=org)

    @API.test
    @action(detail=True, methods=['post'], url_path='test')
    def test_connection(self, request, pk=None):
        connection = self.get_object()
        from apps.inventory.adapters.base import PortalError
        from apps.inventory.sync_engine import _adapter_for
        try:
            adapter = _adapter_for(connection)
            listings = adapter.poll_listings(limit=1)
            return Response({'status': 'connected', 'detail': f'Got {len(listings)} listing(s)',
                             'listings': len(listings)})
        except PortalError as exc:
            # KI-149: the reason, never the URL or exception text (some portals take the key in the URL).
            return Response({'status': 'error', 'code': exc.code, 'detail': str(exc)},
                            status=status.HTTP_200_OK)
        except Exception as exc:
            logger.warning('inventory test failed for %s: %s', connection.pk, type(exc).__name__)
            return Response({'status': 'error', 'code': 'inventory.portal_unreachable',
                             'detail': 'The platform could not be reached.'},
                            status=status.HTTP_200_OK)

    @API.sync
    @action(detail=True, methods=['post'], url_path='sync')
    def trigger_sync(self, request, pk=None):
        connection = self.get_object()
        from apps.inventory.tasks import sync_external_platform
        connection.sync_status = 'syncing'
        connection.save(update_fields=['sync_status'])
        sync_external_platform.delay(str(connection.id))
        return Response({'detail': 'Sync queued.'}, status=status.HTTP_202_ACCEPTED)

    @API.logs
    @action(detail=True, methods=['get'], url_path='logs', pagination_class=None)
    def logs(self, request, pk=None):
        connection = self.get_object()
        records = WebhookDeliveryRecord.objects.filter(connection=connection).order_by('-created_at')[:100]
        serializer = WebhookDeliveryRecordSerializer(records, many=True)
        return Response(serializer.data)


class SyncConflictAlertViewSet(viewsets.GenericViewSet,
                                viewsets.mixins.ListModelMixin,
                                viewsets.mixins.RetrieveModelMixin):
    serializer_class   = SyncConflictAlertSerializer
    permission_classes = [IsAuthenticated, _IsOrgAdminOrAdmin]

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):     # schema generation (T-1091)
            return SyncConflictAlert.objects.none()
        user = self.request.user
        if user.role == 'admin':
            return SyncConflictAlert.objects.select_related('org', 'property', 'connection').all()
        org = _get_org(user)
        if not org:
            return SyncConflictAlert.objects.none()
        return SyncConflictAlert.objects.filter(org=org).select_related('property', 'connection')

    @API.resolve
    @action(detail=True, methods=['patch'], url_path='resolve')
    def resolve(self, request, pk=None):
        alert = self.get_object()
        resolution = request.data.get('resolution')
        if resolution not in ('internal_wins', 'external_wins', 'manual'):
            raise ApiError('Invalid resolution.', 'inventory.invalid_resolution', 400)
        alert.resolution  = resolution
        alert.resolved_at = timezone.now()
        alert.resolved_by = request.user
        alert.save(update_fields=['resolution', 'resolved_at', 'resolved_by'])
        return Response(SyncConflictAlertSerializer(alert).data)
