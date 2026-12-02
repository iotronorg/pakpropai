from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import openapi as API
from .models import Notification


def _serialize(n: Notification) -> dict:
    return {
        'id':         str(n.id),
        'title':      n.title,
        'message':    n.message,
        'channel':    n.channel,
        'status':     n.status,
        'is_read':    n.is_read,
        'created_at': n.created_at.isoformat(),
        'sent_at':    n.sent_at.isoformat() if n.sent_at else None,
        # FBG-007: what a click opens
        'event':      n.event or None,
        'path':       n.path or None,
        'entity':     {'type': n.entity_type, 'id': n.entity_id} if n.entity_type and n.entity_id else None,
        'organization_id': str(n.organization_id) if n.organization_id else None,
    }


class NotificationListView(APIView):
    """GET /notifications/ — authenticated user's own notification inbox."""
    permission_classes = [IsAuthenticated]

    @API.inbox
    def get(self, request):
        qs = (
            Notification.objects
            .filter(user=request.user)
            .order_by('-created_at')
        )

        unread_only = request.query_params.get('unread') == 'true'
        if unread_only:
            qs = qs.filter(is_read=False)

        from apps.core.query_params import limit_offset
        limit, offset = limit_offset(request.query_params, default=50, maximum=200)
        total  = qs.count()
        items  = qs[offset: offset + limit]

        return Response({
            'count':        total,
            'unread_count': Notification.objects.filter(user=request.user, is_read=False).count(),
            'results':      [_serialize(n) for n in items],
        })


class MarkReadView(APIView):
    """POST /notifications/mark-read/ — mark notifications as read.
    Body: { "ids": ["uuid1", "uuid2"] } or {} to mark all as read.
    """
    permission_classes = [IsAuthenticated]

    @API.mark_read
    def post(self, request):
        ids = request.data.get('ids')
        qs = Notification.objects.filter(user=request.user, is_read=False)
        if ids:
            qs = qs.filter(id__in=ids)
        updated = qs.update(is_read=True)
        return Response({'marked_read': updated})


class PushDeviceSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)
    platform = serializers.ChoiceField(choices=['android', 'ios', 'web'], required=False, default='android')


class PushDeviceView(APIView):
    """POST: register this app install for push (T-4100). DELETE: unregister it (e.g. on sign-out)."""
    permission_classes = [IsAuthenticated]

    @extend_schema(request=PushDeviceSerializer, responses={204: None})
    def post(self, request):
        from .models import PushDevice
        s = PushDeviceSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        # A token belongs to one install: after a sign-in by someone else it moves to them.
        PushDevice.objects.update_or_create(token=d['token'], defaults={
            'user': request.user, 'platform': d['platform'], 'is_active': True})
        if PushDevice.objects.filter(user=request.user, is_active=True).count() > 20:
            old = PushDevice.objects.filter(user=request.user, is_active=True).order_by('last_seen_at')[:5]
            PushDevice.objects.filter(pk__in=list(old.values_list('pk', flat=True))).update(is_active=False)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=PushDeviceSerializer, responses={204: None})
    def delete(self, request):
        from .models import PushDevice
        token = (request.data or {}).get('token') or request.query_params.get('token', '')
        PushDevice.objects.filter(user=request.user, token=token).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

