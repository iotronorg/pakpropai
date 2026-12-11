"""
Pending-action API (T-2012): the signed-in user lists, confirms or declines the
side-effect actions the assistant proposed to them.
"""
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import exceptions, serializers
from rest_framework.generics import ListAPIView, get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.utils import timezone

from . import confirmation
from .models import PendingAction


class ActionNotPending(exceptions.APIException):
    """409; FBG-152: ``status`` says why (expired, executed, superseded, paused, …)."""
    status_code = 409
    default_code = 'action_not_pending'

    def __init__(self, state: str):
        super().__init__({'detail': f'This action is {state}.', 'status': state})


_REPLY_LINE = 'Reply *YES* to confirm or *NO* to cancel.'


def split_prompt(prompt: str) -> tuple[str, str]:
    """``(question, summary)`` of a stored prompt, without the WhatsApp reply instruction (FBG-152)."""
    parts = (prompt or '').split('\n\n')
    if parts and parts[-1].strip() == _REPLY_LINE:
        parts = parts[:-1]
    return (parts[0] if parts else ''), '\n\n'.join(parts[1:])


class PendingActionSerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(read_only=True, allow_null=True,
                                            help_text='FBG-152: the organization it acts for; null: none')
    question = serializers.SerializerMethodField(help_text='FBG-152: the question, without the WhatsApp '
                                                           '"Reply YES" line (English; translate by `tool`)')
    summary = serializers.SerializerMethodField(help_text='FBG-152: what will be done (English)')

    class Meta:
        model = PendingAction
        fields = ['id', 'tool', 'side_effect', 'organization_id', 'prompt', 'question', 'summary', 'status',
                  'created_at', 'expires_at', 'confirmed_at', 'resolved_at']
        read_only_fields = fields

    def get_question(self, obj) -> str:
        return split_prompt(obj.prompt)[0]

    def get_summary(self, obj) -> str:
        return split_prompt(obj.prompt)[1]


class ConfirmResultSerializer(serializers.Serializer):
    action = PendingActionSerializer()
    message = serializers.CharField(help_text='The result as written for WhatsApp (English)')
    ok = serializers.BooleanField(help_text='FBG-152: the action ran and succeeded (`action.status` executed)')
    outcome = serializers.JSONField(help_text='FBG-152: ids of what was made or changed (listing_id, '
                                              'appointment_id, …); no personal data')


_NOT_PENDING = OpenApiResponse(
    description='Not pending any more: `status` is expired, executing, executed, failed, declined, superseded '
                'or paused (the assistant is stopped; the action stays pending), `error_info.code` '
                'action_not_pending')


def _own(request, pk) -> PendingAction:
    return get_object_or_404(PendingAction.objects.select_related('organization', 'user'),
                             pk=pk, user=request.user)


class PendingActionListView(ListAPIView):
    """The caller's open actions, newest first."""
    permission_classes = [IsAuthenticated]
    serializer_class = PendingActionSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return PendingAction.objects.none()
        return PendingAction.objects.filter(user=self.request.user, status=PendingAction.Status.PENDING,
                                            expires_at__gt=timezone.now())


class PendingActionConfirmView(APIView):
    """Run the stored action once. 409 if it expired, was resolved or was replaced."""
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: ConfirmResultSerializer,
                                            409: _NOT_PENDING})
    def post(self, request, pk):
        action = _own(request, pk)
        from apps.whatsapp.models import WhatsAppSession
        if WhatsAppSession.objects.filter(
                user=request.user,
                conversation_mode=WhatsAppSession.ConversationMode.BLOCKED).exists():
            raise exceptions.PermissionDenied('Your account is suspended pending compliance review.')
        try:
            result = confirmation.confirm(action, 'api')
        except confirmation.NotConfirmable as exc:
            raise ActionNotPending(exc.status) from exc
        return Response({'action': PendingActionSerializer(action).data,
                         'message': confirmation.result_text(result),
                         'ok': action.status == PendingAction.Status.EXECUTED,
                         'outcome': {k: v for k, v in (action.result or {}).items() if k != 'ms'}})


class PendingActionDeclineView(APIView):
    """Cancel an open action."""
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: PendingActionSerializer,
                                            409: _NOT_PENDING})
    def post(self, request, pk):
        action = _own(request, pk)
        try:
            confirmation.decline(action)
        except confirmation.NotConfirmable as exc:
            raise ActionNotPending(exc.status) from exc
        return Response(PendingActionSerializer(action).data)
