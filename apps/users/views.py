import logging
from datetime import timedelta
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from django.middleware.csrf import get_token as get_csrf_token
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError
from apps.core.throttles import LoginAccountThrottle, LoginIPThrottle, OtpSendThrottle, OtpDailyThrottle
from apps.core.permissions import PlatformUsersRead, PlatformUsersWrite

_ACCESS_LIFETIME  = int(settings.SIMPLE_JWT.get('ACCESS_TOKEN_LIFETIME',  timedelta(minutes=15)).total_seconds())
_REFRESH_LIFETIME = int(settings.SIMPLE_JWT.get('REFRESH_TOKEN_LIFETIME', timedelta(days=7)).total_seconds())
_COOKIE_SAMESITE  = 'Lax'
_COOKIE_SECURE    = not settings.DEBUG  # True in production


def _cookie_domain():
    """FBG-028: ``AUTH_COOKIE_DOMAIN`` shares the cookies between the app and API hosts."""
    return getattr(settings, 'AUTH_COOKIE_DOMAIN', None) or None


def _set_auth_cookies(response, access_token: str, refresh_token: str, role: str = ''):
    """Attach httpOnly auth cookies to a DRF Response."""
    response.set_cookie(
        'access_token', access_token,
        max_age=_ACCESS_LIFETIME,
        httponly=True,
        samesite=_COOKIE_SAMESITE,
        secure=_COOKIE_SECURE,
        path='/', domain=_cookie_domain(),
    )
    response.set_cookie(
        'refresh_token', refresh_token,
        max_age=_REFRESH_LIFETIME,
        httponly=True,
        samesite=_COOKIE_SAMESITE,
        secure=_COOKIE_SECURE,
        path='/', domain=_cookie_domain(),
    )
    # user_role is set server-side (httponly=True) so XSS cannot spoof role-based routing.
    # Next.js middleware reads this cookie for dashboard routing decisions.
    if role:
        response.set_cookie(
            'user_role', role,
            max_age=_REFRESH_LIFETIME,
            httponly=True,
            samesite=_COOKIE_SAMESITE,
            secure=_COOKIE_SECURE,
            path='/', domain=_cookie_domain(),
        )


def _clear_auth_cookies(response):
    """Delete auth cookies from the client."""
    for name in ('access_token', 'refresh_token', 'user_role'):
        response.delete_cookie(name, path='/', samesite=_COOKIE_SAMESITE, domain=_cookie_domain())

from django.contrib.auth import get_user_model
from .models import User
from .serializers import (
    SendOTPSerializer, VerifyOTPSerializer, UserSerializer, UserListSerializer,
    UserCreateSerializer, PasswordLoginSerializer, PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer, PasswordChangeSerializer,
    RegistrationOTPVerifySerializer, EmailCodeRequestSerializer, EmailCodeConfirmSerializer,
)
from . import openapi as API
from .services import EmailCodeService, OTPService
from apps.core.errors import ApiError

logger = logging.getLogger(__name__)


def _claim_invites(user) -> None:
    """FBG-075: the person just proved the number; invitations sent to it become theirs."""
    from apps.organizations.membership import claim_invites
    claim_invites(user)


def _awaiting_org_verification(phone: str) -> bool:
    """FBG-086: the number belongs to an organization owner whose sign-up code was never confirmed."""
    from apps.organizations.models import OrganizationMembership
    return OrganizationMembership.objects.filter(
        user__phone=phone, user__is_phone_verified=False, user__is_active=True,
        role='owner', is_active=True,
    ).exists()


def _require_email_codes() -> None:
    if not EmailCodeService.available():
        raise ApiError('Codes by email are not available.', 'auth.email_unavailable', 409)


class SendOTPView(APIView):
    email_codes = True                         # OtpSendThrottle: emailed codes have their own limit
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]
    ALLOWED_PURPOSES = ('otp_login', 'registration_verify', 'org_registration')
    throttle_classes = [OtpSendThrottle, OtpDailyThrottle]

    @API.send_otp
    def post(self, request):
        serializer = SendOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = serializer.validated_data['phone']

        # KI-030: other purposes (password_reset, org_registration) are issued only
        # by their own endpoints, with their own checks.
        purpose = request.data.get('purpose') or 'otp_login'
        if purpose not in self.ALLOWED_PURPOSES:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'purpose': f"Must be one of: {', '.join(self.ALLOWED_PURPOSES)}."})
        if serializer.validated_data['channel'] == 'email':
            if purpose != 'otp_login':         # the other purposes prove the phone number
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'channel': 'This code can only be sent by WhatsApp.'})
            _require_email_codes()
            EmailCodeService.send(phone, 'email_login')
            return Response({'message': 'If this account has a verified email address, a code was sent to it.',
                             'phone': phone}, status=status.HTTP_200_OK)
        if purpose == 'org_registration' and not _awaiting_org_verification(phone):
            # FBG-086: a new code only for an organization sign-up that waits for it. Same answer
            # otherwise, so the endpoint does not reveal which numbers have registered.
            return Response({'message': 'OTP sent to your WhatsApp.', 'phone': phone}, status=status.HTTP_200_OK)
        try:
            otp = OTPService.issue(phone, purpose=purpose)
        except ValueError as exc:
            raise ApiError(str(exc), 'auth.otp_rate_limited', 429)

        if settings.DEBUG:
            logger.warning("OTP for %s: %s", phone, otp.code)

        # Fire async delivery — non-blocking, retries up to 3× on failure.
        # Delivery errors (WhatsApp sandbox limits, network) must never crash this endpoint.
        # The OTP is already issued; the user can still receive it via the logged code in dev.
        try:
            from apps.notifications.delivery import enqueue_otp
            enqueue_otp(otp)  # outbox (ADR-014): the broker sees only the row id
        except Exception:
            logger.warning("OTP WhatsApp delivery failed for %s — OTP was issued but not sent.", phone)

        return Response(
            {'message': 'OTP sent to your WhatsApp.', 'phone': phone},
            status=status.HTTP_200_OK,
        )


class VerifyOTPView(APIView):
    email_codes = True
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]
    throttle_classes = [OtpSendThrottle, OtpDailyThrottle]

    @API.verify_otp
    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        phone = serializer.validated_data['phone']
        code  = serializer.validated_data['code']

        by_email = serializer.validated_data['channel'] == 'email'
        try:
            if by_email:
                user = EmailCodeService.verify(phone, code, 'email_login')
                user.last_active = timezone.now()
                user.save(update_fields=['last_active'])
            else:
                user = OTPService.verify_login(phone, code)
        except ValueError as exc:
            raise ApiError(str(exc), 'auth.otp_invalid', 400)

        if not user.is_active:
            raise ApiError('Your account has been deactivated. Please contact support.', 'auth.account_deactivated', 403)

        from .mfa import login_response              # T-1011: second factor when enrolled
        if not by_email:                            # an emailed code does not prove the number
            _claim_invites(user)
        return login_response(user, {'user': UserSerializer(user).data}, request=request)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @API.me
    def get(self, request):
        from .session import SessionSerializer        # FBG-001: memberships, MFA, moderation, flags
        return Response(SessionSerializer(request.user).data)

    @API.me_update
    def patch(self, request):
        from .session import SessionSerializer
        serializer = SessionSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


#: How long after a rotation the replaced refresh token counts as "superseded" rather than reused (QA-BE-037).
REFRESH_SUPERSEDED_GRACE = timedelta(seconds=60)


def _superseded_by_rotation(raw) -> bool:
    """A genuine refresh token, refused only because a refresh of the same live session rotated it moments ago.

    That is the loser of two tabs refreshing at once. Signature and expiry are still checked; a token that was
    signed out (its session ended), reused after the grace period, or belongs to no live session is not
    superseded. Nothing is issued for it: the answer only spares the browser's newer cookies.
    """
    from rest_framework_simplejwt.exceptions import TokenBackendError
    from rest_framework_simplejwt.settings import api_settings as jwt_settings
    from rest_framework_simplejwt.state import token_backend
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
    from . import sessions
    from .models import UserSession
    try:
        payload = token_backend.decode(raw, verify=True)
    except TokenBackendError:
        return False
    jti, sid = payload.get(jwt_settings.JTI_CLAIM), payload.get(sessions.CLAIM)
    if payload.get(jwt_settings.TOKEN_TYPE_CLAIM) != 'refresh' or not jti or not sid:
        return False
    recently = timezone.now() - REFRESH_SUPERSEDED_GRACE
    if not BlacklistedToken.objects.filter(token__jti=jti, blacklisted_at__gte=recently).exists():
        return False
    try:
        return UserSession.objects.filter(pk=sid, user_id=payload.get(jwt_settings.USER_ID_CLAIM),
                                          ended_at__isnull=True).exclude(jti=jti).exists()
    except (ValueError, DjangoValidationError):
        return False


class CookieTokenRefreshView(APIView):
    """POST /auth/token/refresh/ — issue a new access token from the httpOnly refresh cookie.

    Mirrors simplejwt's TokenRefreshSerializer rotation logic: when
    ROTATE_REFRESH_TOKENS=True, the old refresh token is blacklisted and a new
    refresh token is issued alongside the new access token.
    """
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]

    @API.token_refresh
    def post(self, request):
        from rest_framework_simplejwt.settings import api_settings as jwt_settings

        raw_refresh = request.COOKIES.get('refresh_token')
        if not raw_refresh:
            raise ApiError('No refresh token cookie.', 'auth.refresh_missing', 401)
        try:
            refresh = RefreshToken(raw_refresh)
            new_access = str(refresh.access_token)
        except TokenError as exc:
            if _superseded_by_rotation(raw_refresh):
                # QA-BE-037: another tab won a concurrent refresh; its new cookies are in the browser.
                # Clearing cookies here would delete them and sign the person out everywhere.
                return Response({'error': 'This refresh token was just replaced.', 'code': 'auth.refresh_superseded'},
                                status=status.HTTP_401_UNAUTHORIZED)
            response = Response({'error': str(exc), 'code': 'auth.refresh_invalid'}, status=status.HTTP_401_UNAUTHORIZED)
            _clear_auth_cookies(response)
            return response
        from . import sessions
        if sessions.refused(refresh):                                       # FBG-080: signed out elsewhere
            response = Response({'error': 'This session was signed out.', 'code': 'auth.session_ended'},
                                status=status.HTTP_401_UNAUTHORIZED)
            _clear_auth_cookies(response)
            return response
        # T-1011: a session that skipped the second factor cannot be renewed.
        from .mfa import token_acceptable
        owner = User.objects.filter(pk=refresh.get(jwt_settings.USER_ID_CLAIM)).first()
        if owner is not None and not owner.is_active:                      # FBG-104: its own code
            response = Response({'error': 'User is inactive', 'code': 'user_inactive'},
                                status=status.HTTP_401_UNAUTHORIZED)
            _clear_auth_cookies(response)
            return response
        if owner is None or not token_acceptable(owner, refresh):
            response = Response({'error': 'Multi-factor authentication required. Log in again.', 'code': 'auth.mfa_required'},
                                status=status.HTTP_401_UNAUTHORIZED)
            _clear_auth_cookies(response)
            return response

        # Mirror simplejwt TokenRefreshSerializer rotation behaviour.
        # Without this, the old refresh token stays valid for its full 7-day
        # lifetime even though ROTATE_REFRESH_TOKENS=True — breaking the
        # sliding session security model.
        new_raw_refresh = raw_refresh
        if jwt_settings.ROTATE_REFRESH_TOKENS:
            if jwt_settings.BLACKLIST_AFTER_ROTATION:
                try:
                    refresh.blacklist()
                except AttributeError:
                    pass  # token_blacklist app not in INSTALLED_APPS — safe to skip
            refresh.set_jti()
            refresh.set_exp()
            refresh.set_iat()
            refresh.outstand()          # listed like the first one, so password change and revoke find it
            sessions.renewed(owner, refresh, request)
            new_access = str(refresh.access_token)
            new_raw_refresh = str(refresh)

        response = Response({'detail': 'Token refreshed.'})
        response.set_cookie(
            'access_token', new_access,
            max_age=_ACCESS_LIFETIME,
            httponly=True,
            samesite=_COOKIE_SAMESITE,
            secure=_COOKIE_SECURE,
            path='/', domain=_cookie_domain(),
        )
        if jwt_settings.ROTATE_REFRESH_TOKENS:
            response.set_cookie(
                'refresh_token', new_raw_refresh,
                max_age=_REFRESH_LIFETIME,
                httponly=True,
                samesite=_COOKIE_SAMESITE,
                secure=_COOKIE_SECURE,
                path='/', domain=_cookie_domain(),
            )
        return response


class LogoutView(APIView):
    """POST /auth/logout/ — blacklist the refresh token and clear auth cookies."""
    # FBG-085: an erased or deactivated account can still sign out. The refresh cookie itself is the
    # proof; SameSite=Lax keeps other sites from sending it.
    authentication_classes = []
    permission_classes = [AllowAny]

    @API.logout
    def post(self, request):
        raw_refresh = request.COOKIES.get('refresh_token') or request.data.get('refresh', '')
        response = Response({'detail': 'Logged out.'}, status=status.HTTP_200_OK)
        if raw_refresh:
            try:
                from . import sessions
                from .models import UserSession
                refresh = RefreshToken(raw_refresh)
                refresh.blacklist()
                if refresh.get(sessions.CLAIM):
                    sessions.end(UserSession.objects.filter(pk=refresh[sessions.CLAIM], ended_at__isnull=True))
            except TokenError:
                pass  # already expired — still clear cookies
        _clear_auth_cookies(response)
        return response


class UserListView(APIView):
    """
    Platform user management. Reads: super, ops, compliance and support admins. Writes (create, edit):
    super and ops admins only (FBG-107, matrix §5.2). Activation changes go through ``deactivate/`` and
    ``reactivate/`` (reason + audit); there is no hard delete (owner 2026-12-08).
    """
    permission_classes = [PlatformUsersRead]

    def get_permissions(self):
        if self.request.method in ('POST', 'PATCH', 'PUT', 'DELETE'):
            return [PlatformUsersWrite()]
        return super().get_permissions()

    def _require_admin(self, request):
        if request.user.role != User.Role.ADMIN:
            raise ApiError('Admin access required.', 'users.admin_required', 403)

    @API.users_list
    def get(self, request):
        from rest_framework.pagination import PageNumberPagination
        from .serializers import UserAdminListSerializer
        self._require_admin(request)
        qs = User.objects.all().order_by('-created_at', '-pk')
        role = request.query_params.get('role')
        if role:
            qs = qs.filter(role=role)
        active = (request.query_params.get('is_active') or '').lower()
        if active in ('true', 'false', '1', '0'):                               # FBG-106
            qs = qs.filter(is_active=active in ('true', '1'))
        search = request.query_params.get('search')
        if search:
            qs = qs.filter(Q(phone__icontains=search) | Q(name__icontains=search) | Q(email__icontains=search))
        page = PageNumberPagination()
        page.page_size_query_param, page.max_page_size = 'page_size', 100
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(UserAdminListSerializer(rows, many=True).data)

    @API.users_create
    def post(self, request):
        from apps.core.models import AuditLog
        self._require_admin(request)
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get('role') == User.Role.ADMIN and not _is_super(request.user):
            raise ApiError('Only a super admin creates admin accounts.', 'users.admin_role_super_only', 403)
        user = serializer.save()
        AuditLog.log(actor=request.user, action=AuditLog.Action.CREATE, target=user,
                     detail=f'Account created with role {user.role}', after={'role': user.role}, request=request)
        return Response(UserListSerializer(user).data, status=status.HTTP_201_CREATED)

    @API.user_update
    def patch(self, request, pk):
        from apps.core.models import AuditLog
        self._require_admin(request)
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            raise ApiError('Not found.', 'users.not_found', 404)
        if 'is_active' in request.data and _as_bool(request.data.get('is_active')) != user.is_active:
            raise ApiError('Use deactivate/ or reactivate/ with a reason.', 'users.use_activation_action', 400)
        new_role = request.data.get('role')
        if new_role is not None and new_role != user.role:
            if User.Role.ADMIN in (new_role, user.role) and not _is_super(request.user):
                raise ApiError('Only a super admin grants or removes the admin account type.',
                               'users.admin_role_super_only', 403)
            if str(user.pk) == str(request.user.pk):
                raise ApiError('You cannot change your own account type.', 'users.cannot_change_own_role', 400)
        old_role = user.role
        serializer = UserListSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if user.role != old_role:
            from .mfa import revoke_sessions
            AuditLog.log(actor=request.user, action=AuditLog.Action.CONFIG, target=user,
                         detail=f'Account type {old_role} → {user.role}', before={'role': old_role},
                         after={'role': user.role}, request=request)
            revoke_sessions(user)                     # the new account type applies from the next sign-in
        return Response(serializer.data)

    @extend_schema(exclude=True)
    def delete(self, request, pk):
        raise ApiError('Accounts are not deleted here. Use deactivate/ (erasure is a privacy request).',
                       'users.hard_delete_removed', 405)


def _is_super(user) -> bool:
    from apps.core.permissions import is_platform_role
    return is_platform_role(user)                     # super admin only (no role-less fallback: SEC-ADM-001)


def _as_bool(value) -> bool:
    return str(value).lower() in ('true', '1') if not isinstance(value, bool) else value


class UserCollectionView(UserListView):
    """``/auth/users/``: list and create. ``PATCH``/``DELETE`` here had no ``pk`` and failed with a 500."""
    http_method_names = ['get', 'post', 'head', 'options']


class UserDetailView(UserListView):
    """``/auth/users/<pk>/``: read (FBG-039: memberships, MFA, platform role) and update one account."""
    http_method_names = ['get', 'patch', 'delete', 'options']

    @API.user_detail
    def get(self, request, pk):
        from .admin_views import UserAdminDetailSerializer, _user
        self._require_admin(request)
        return Response(UserAdminDetailSerializer(_user(pk)).data)


class NotificationPreferencesView(APIView):
    """GET/PATCH /auth/me/notification-preferences/ — per-user channel + event opt-outs."""
    permission_classes = [IsAuthenticated]

    def _get_prefs(self, user):
        from apps.notifications.models import UserNotificationPreference
        prefs, _ = UserNotificationPreference.objects.get_or_create(user=user)
        return prefs

    @API.preferences
    def get(self, request):
        from apps.notifications.serializers import NotificationPreferenceSerializer
        return Response(NotificationPreferenceSerializer(self._get_prefs(request.user)).data)

    @API.preferences_update
    def patch(self, request):
        from apps.notifications.serializers import NotificationPreferenceSerializer
        prefs = self._get_prefs(request.user)
        serializer = NotificationPreferenceSerializer(prefs, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class CsrfTokenView(APIView):
    """
    GET /auth/csrf/
    Seeds the csrftoken cookie for browser clients.  Must be called once on
    app load before any state-mutating request.  No authentication required.
    """
    permission_classes = [AllowAny]
    authentication_classes = []  # no auth so CSRF middleware can set the cookie freely
    throttle_classes = []        # FBG-126: reads nothing, writes only the cookie; an office behind one address
                                 # must never be left without it (was the 30/min anonymous limit)

    @API.csrf
    def get(self, request):
        return Response({'csrfToken': get_csrf_token(request)})


class PasswordLoginView(APIView):
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]
    throttle_classes   = [LoginAccountThrottle, LoginIPThrottle]   # FBG-089 (was the OTP limit, per IP)

    @API.password_login
    def post(self, request):
        serializer = PasswordLoginSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        identifier = serializer.validated_data['identifier']
        password   = serializer.validated_data['password']

        UserModel = get_user_model()
        user = (
            UserModel.objects.filter(phone=identifier).first()
            or UserModel.objects.filter(email=identifier).first()
        )
        if user is None and '@' in identifier:
            # UX-J12: "Ali@x.com" signs in as "ali@x.com". Emails aren't unique: only when one account fits.
            same = list(UserModel.objects.filter(email__iexact=identifier)[:2])
            user = same[0] if len(same) == 1 else None

        if user is not None and not user.has_usable_password():
            return Response(
                {'detail': 'No password set. Use Forgot Password to set one.'},
                status=400,
            )

        if user is None or not user.check_password(password):
            return Response({'detail': 'Invalid credentials.'}, status=401)

        if not user.is_active:
            return Response({'detail': 'Account is inactive.'}, status=403)

        from .mfa import login_response              # T-1011: second factor when enrolled
        return login_response(user, UserSerializer(user).data, request=request)


class RegistrationOTPVerifyView(APIView):
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]
    throttle_classes   = [OtpSendThrottle]

    @API.registration_verify
    def post(self, request):
        serializer = RegistrationOTPVerifySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        phone = serializer.validated_data['phone']
        code  = serializer.validated_data['code']

        try:
            OTPService.verify(phone, code, purpose='registration_verify')
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=400)

        UserModel = get_user_model()
        user = UserModel.objects.filter(phone=phone).first()
        if not user:
            return Response({'detail': 'User not found.'}, status=400)
        user.is_phone_verified = True
        user.save(update_fields=['is_phone_verified'])
        _claim_invites(user)
        return Response(
            {'detail': 'Phone verified. Your account is pending admin approval.'},
            status=200,
        )


class PasswordResetRequestView(APIView):
    email_codes = True
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]
    throttle_classes   = [OtpSendThrottle, OtpDailyThrottle]

    @API.reset_request
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        phone     = serializer.validated_data['phone']
        if serializer.validated_data['channel'] == 'email':
            _require_email_codes()
            EmailCodeService.send(phone, 'email_password_reset')
            return Response({'detail': 'If that account has a verified email address, a reset code was sent to it.'},
                            status=200)
        UserModel = get_user_model()
        user      = UserModel.objects.filter(phone=phone).first()

        if user:
            try:
                otp = OTPService.issue(phone, purpose='password_reset')
                try:
                    from apps.notifications.delivery import enqueue_otp
                    enqueue_otp(otp)
                except Exception:
                    logger.warning("OTP delivery failed for %s during password reset.", phone)
            except ValueError:
                pass  # rate-limited — still return 200 (no enumeration)

        return Response(
            {'detail': 'If that phone is registered, a reset code was sent.'},
            status=200,
        )


class PasswordResetConfirmView(APIView):
    email_codes = True
    authentication_classes = []                # FBG-085: a dead cookie must not block signing in
    permission_classes = [AllowAny]
    throttle_classes   = [OtpSendThrottle]

    @API.reset_confirm
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        phone        = serializer.validated_data['phone']
        code         = serializer.validated_data['code']
        new_password = serializer.validated_data['new_password']

        try:
            if serializer.validated_data['channel'] == 'email':
                EmailCodeService.verify(phone, code, 'email_password_reset')
            else:
                OTPService.verify(phone, code, purpose='password_reset')
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=400)

        UserModel = get_user_model()
        user = UserModel.objects.filter(phone=phone).first()
        if not user:
            return Response({'detail': 'User not found.'}, status=400)
        if not user.is_active:
            # QA-BE-003: like password and OTP sign-in. A reset must not hand a deactivated account a session.
            raise ApiError('Your account has been deactivated. Please contact support.', 'auth.account_deactivated', 403)

        from django.utils import timezone
        from rest_framework_simplejwt.token_blacklist.models import OutstandingToken, BlacklistedToken
        for token in OutstandingToken.objects.filter(user=user, expires_at__gt=timezone.now()):
            BlacklistedToken.objects.get_or_create(token=token)

        user.set_password(new_password)
        user.save(update_fields=['password'])

        # T-1011: a reset proves phone or email access only; an enrolled user still needs the second factor.
        from .mfa import login_response
        return login_response(user, UserSerializer(user).data, request=request)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    @API.password_change
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        current_password = serializer.validated_data['current_password']
        new_password     = serializer.validated_data['new_password']

        if not request.user.check_password(current_password):
            return Response({'detail': 'Current password is incorrect.'}, status=400)

        request.user.set_password(new_password)
        request.user.save(update_fields=['password'])

        from django.utils import timezone
        from rest_framework_simplejwt.token_blacklist.models import OutstandingToken, BlacklistedToken
        for token in OutstandingToken.objects.filter(user=request.user, expires_at__gt=timezone.now()):
            BlacklistedToken.objects.get_or_create(token=token)

        return Response({'detail': 'Password updated.'}, status=200)


class EmailCodeRequestView(APIView):
    """
    POST /auth/me/email/send-code/ {current_password} — email a code to the account's address.
    The password is asked because a verified address becomes a way to sign in: a borrowed
    session must not be able to add one.
    """
    permission_classes = [IsAuthenticated]

    @API.email_send_code
    def post(self, request):
        serializer = EmailCodeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        _require_email_codes()
        if not user.email:
            raise ApiError('Add an email address to your profile first.', 'auth.email_missing', 400)
        if not user.has_usable_password():
            raise ApiError('Set a password first.', 'auth.password_not_set', 400)
        if not user.check_password(serializer.validated_data['current_password']):
            raise ApiError('Current password is incorrect.', 'auth.password_wrong', 400)
        try:
            EmailCodeService.issue_to(user, 'email_verify')
        except ValueError as exc:
            raise ApiError(str(exc), 'auth.otp_rate_limited', 429)
        return Response({'detail': 'Code sent.'})


class EmailCodeConfirmView(APIView):
    """POST /auth/me/email/verify/ {code} — the address is the person's: sign-in codes may go to it."""
    permission_classes = [IsAuthenticated]

    @API.email_verify
    def post(self, request):
        serializer = EmailCodeConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        try:
            # Bound to the address: a code sent to an earlier one does not verify the current one.
            OTPService.verify(user.phone, serializer.validated_data['code'], purpose='email_verify', bind=user.email)
        except ValueError as exc:
            raise ApiError(str(exc), 'auth.otp_invalid', 400)
        user.verified_email = user.email
        user.save(update_fields=['verified_email'])
        return Response({'detail': 'Email address verified.'})


class LinkTokenExchangeView(APIView):
    """
    POST /auth/link-token/exchange/ {token} — trade a signed message link for a 30-minute
    session limited to that one page (FBG-014). 400 ``link_token.invalid|expired|used``.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiResponse(description='{scope, object_id, path, access, expires_in}')})
    def post(self, request):
        from apps.core.errors import ApiError
        from . import link_tokens as LT
        token = (request.data or {}).get('token') if isinstance(request.data, dict) else None
        try:
            user, scope, object_id = LT.exchange(str(token or ''))
        except LT.LinkTokenError as exc:
            raise ApiError('This link is no longer valid. Sign in to continue.', f'link_token.{exc}', 400) from None
        access = LT.access_token(user, scope, object_id)
        seconds = int(LT.ACCESS_LIFETIME.total_seconds())
        resp = Response({'scope': scope, 'object_id': object_id, 'path': LT.page(scope, object_id),
                         'access': str(access), 'expires_in': seconds})
        resp.set_cookie('access_token', str(access), max_age=seconds, httponly=True, samesite=_COOKIE_SAMESITE,
                        secure=_COOKIE_SECURE, path='/', domain=_cookie_domain())
        return resp
