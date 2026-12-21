"""
Platform user management depth (FBG-021, FBG-039).

* ``GET  auth/users/{id}/``               — account, platform role, MFA state, memberships (any admin; views.py)
* ``POST auth/users/{id}/mfa-reset/``      — remove MFA, end sessions, audited (super/ops admin)
* ``POST auth/users/{id}/deactivate/``     — deactivate with a reason, end sessions, audited (super/ops admin)
* ``POST auth/users/{id}/reactivate/``     — reactivate with a reason, audited (super/ops admin, FBG-107)
* ``PATCH auth/users/{id}/platform-role/`` — grant or revoke a platform sub-role, audited (super admin)
"""
from __future__ import annotations

from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import ApiError
from apps.core.permissions import IsOpsAdmin, IsSuperAdmin

from .models import User
from .serializers import UserListSerializer
from .session import MembershipSummarySerializer, memberships_of

ERROR = OpenApiResponse(description='Refused; `error`/`detail` and `error_info` (ADR-017)')


class UserAdminDetailSerializer(UserListSerializer):
    platform_role = serializers.CharField(read_only=True, allow_null=True)
    mfa_enabled = serializers.BooleanField(read_only=True)
    is_phone_verified = serializers.BooleanField(read_only=True)
    memberships = serializers.SerializerMethodField()

    class Meta(UserListSerializer.Meta):
        fields = UserListSerializer.Meta.fields + ('platform_role', 'mfa_enabled', 'is_phone_verified', 'memberships')

    def get_memberships(self, user) -> list:
        return MembershipSummarySerializer(memberships_of(user, with_features=False), many=True).data


def _user(pk) -> User:
    user = User.objects.filter(pk=pk).first()
    if user is None:
        raise ApiError('Not found.', 'users.not_found', 404)
    return user


def _reason(request, *, required: bool) -> str:
    reason = ' '.join(str(request.data.get('reason') or '').split())[:500]
    if required and not reason:
        raise ApiError('Give a reason.', 'users.reason_required', 400)
    return reason


REASON = inline_serializer('UserActionReason', {'reason': serializers.CharField()})


class UserMfaResetView(APIView):
    permission_classes = [IsOpsAdmin]

    @extend_schema(request=REASON, responses={200: UserAdminDetailSerializer, 400: ERROR, 404: ERROR})
    def post(self, request, pk):
        from .mfa import disable
        user = _user(pk)
        reason = _reason(request, required=True)
        if not user.mfa_enabled:
            raise ApiError('This account has no MFA to reset.', 'users.mfa_not_enabled', 409)
        disable(user, by=request.user, reason=reason)
        return Response(UserAdminDetailSerializer(user).data)


class UserDeactivateView(APIView):
    permission_classes = [IsOpsAdmin]

    @extend_schema(request=REASON, responses={200: UserAdminDetailSerializer, 400: ERROR, 404: ERROR})
    def post(self, request, pk):
        from apps.core.models import AuditLog
        from .mfa import revoke_sessions
        user = _user(pk)
        reason = _reason(request, required=True)
        if user.pk == request.user.pk:
            raise ApiError('You cannot deactivate your own account.', 'users.cannot_deactivate_self', 400)
        if user.is_active:
            User.objects.filter(pk=user.pk).update(is_active=False)
            user.is_active = False
            AuditLog.log(actor=request.user, action=AuditLog.Action.BAN, target=user,
                         detail=f'Account deactivated: {reason}', before={'is_active': True},
                         after={'is_active': False}, request=request)
            revoke_sessions(user)
        return Response(UserAdminDetailSerializer(user).data)


class UserReactivateView(APIView):
    """FBG-107: the way back from ``deactivate/``, with a reason and an audit entry."""
    permission_classes = [IsOpsAdmin]

    @extend_schema(request=REASON, responses={200: UserAdminDetailSerializer, 400: ERROR, 404: ERROR})
    def post(self, request, pk):
        from apps.core.models import AuditLog
        user = _user(pk)
        reason = _reason(request, required=True)
        if not user.is_active:
            User.objects.filter(pk=user.pk).update(is_active=True)
            user.is_active = True
            AuditLog.log(actor=request.user, action=AuditLog.Action.UPDATE, target=user,
                         detail=f'Account reactivated: {reason}', before={'is_active': False},
                         after={'is_active': True}, request=request)
        return Response(UserAdminDetailSerializer(user).data)


class PlatformRoleSerializer(serializers.Serializer):
    platform_role = serializers.ChoiceField(choices=User.PlatformRole.choices, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)


class PlatformRoleView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(request=PlatformRoleSerializer,
                   responses={200: UserAdminDetailSerializer, 400: ERROR, 403: ERROR, 404: ERROR},
                   description='Grant (`platform_role`) or revoke (`null`) a platform sub-role of an admin '
                               'account. Super admins only; never your own; audited (FBG-021).')
    def patch(self, request, pk):
        from apps.core.models import AuditLog
        from .mfa import revoke_sessions
        user = _user(pk)
        data = PlatformRoleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        new = data.validated_data['platform_role'] or None
        if user.pk == request.user.pk:
            raise ApiError('You cannot change your own platform role.', 'users.cannot_change_own_role', 400)
        if new and user.role != User.Role.ADMIN:
            raise ApiError('Platform roles are for admin accounts only.', 'users.platform_role_admin_only', 400)
        old = user.platform_role
        if old != new:
            User.objects.filter(pk=user.pk).update(platform_role=new)
            user.platform_role = new
            AuditLog.log(actor=request.user, action=AuditLog.Action.CONFIG, target=user,
                         detail=f'Platform role {old or "none"} → {new or "none"}'
                                + (f': {data.validated_data.get("reason")}' if data.validated_data.get('reason') else ''),
                         before={'platform_role': old}, after={'platform_role': new}, request=request)
            if old and (not new or new != old):
                revoke_sessions(user)            # a narrower role takes effect on the next sign-in
        return Response(UserAdminDetailSerializer(user).data, status=status.HTTP_200_OK)
