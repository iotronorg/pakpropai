"""Unified inbox endpoints (FBG-005, FBG-026). See ``apps.whatsapp.inbox``."""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import inbox
from .inbox_schema import InboxPageSerializer, InboxRowSerializer


class _IsInboxUser(IsAuthenticated):
    def has_permission(self, request, view):
        from apps.core.scope import CHAT_ADMINS, admin_may_call, is_dashboard_user
        return (super().has_permission(request, view) and is_dashboard_user(request.user)
                and admin_may_call(request, CHAT_ADMINS, write=CHAT_ADMINS))       # KI-159; the only write is "read"


def _session(request, pk):
    from rest_framework.exceptions import NotFound
    from .control import visible_sessions
    s = visible_sessions(request.user).filter(pk=pk).first()
    if s is None:
        raise NotFound('Conversation not found.')
    return s


class InboxView(APIView):
    permission_classes = [_IsInboxUser]

    @extend_schema(parameters=[
        OpenApiParameter('filter', str, enum=list(inbox.FILTERS)), OpenApiParameter('q', str),
        OpenApiParameter('cursor', str), OpenApiParameter('limit', int, description='1–100, default 25')],
        responses={200: InboxPageSerializer})
    def get(self, request):
        return Response(inbox.listing(request.user, request.query_params))


class InboxConversationView(APIView):
    permission_classes = [_IsInboxUser]

    @extend_schema(responses={200: InboxRowSerializer,                                  # FBG-094
                              404: OpenApiResponse(description='Unknown, or not yours to see')})
    def get(self, request, pk):
        row = inbox.one(request.user, pk)
        if row is None:
            from rest_framework.exceptions import NotFound
            raise NotFound('Conversation not found.')
        return Response(row)


class InboxReadView(APIView):
    permission_classes = [_IsInboxUser]

    @extend_schema(request=None, responses={204: None})
    def post(self, request, pk):
        inbox.mark_read(request.user, _session(request, pk))
        return Response(status=204)


class InboxPresenceView(APIView):
    permission_classes = [_IsInboxUser]

    @extend_schema(responses={200: OpenApiResponse(description='{viewers: [{user_id, name, state}]}')})
    def get(self, request, pk):
        from apps.core import presence
        s = _session(request, pk)
        return Response({'session_id': str(s.pk), 'viewers': presence.viewers(s.pk)})
