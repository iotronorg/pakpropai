from . import views as views_link
from django.urls import path
from .views import (
    SendOTPView, VerifyOTPView, MeView, LogoutView,
    CookieTokenRefreshView, UserCollectionView, UserDetailView, NotificationPreferencesView,
    CsrfTokenView, PasswordLoginView, RegistrationOTPVerifyView,
    PasswordResetRequestView, PasswordResetConfirmView, PasswordChangeView,
    EmailCodeRequestView, EmailCodeConfirmView,
)

from .sessions import AuthSessionsView, AuthSessionView
from .admin_views import PlatformRoleView, UserDeactivateView, UserMfaResetView, UserReactivateView
from .mfa_views import (MfaStatusView, MfaVerifyView, RecoveryCodesView, TotpConfirmView,
                        TotpDisableView, TotpReplaceConfirmView, TotpReplaceView, TotpSetupView)

urlpatterns = [
    # MFA (T-1011)
    path('mfa/',                        MfaStatusView.as_view(),   name='mfa-status'),
    path('mfa/verify/',                 MfaVerifyView.as_view(),   name='mfa-verify'),
    path('mfa/totp/setup/',             TotpSetupView.as_view(),   name='mfa-totp-setup'),
    path('mfa/totp/confirm/',           TotpConfirmView.as_view(), name='mfa-totp-confirm'),
    path('mfa/totp/replace/',           TotpReplaceView.as_view(), name='mfa-totp-replace'),
    path('mfa/totp/replace/confirm/',   TotpReplaceConfirmView.as_view(), name='mfa-totp-replace-confirm'),
    path('mfa/totp/disable/',           TotpDisableView.as_view(), name='mfa-totp-disable'),
    path('mfa/recovery-codes/',         RecoveryCodesView.as_view(), name='mfa-recovery-codes'),
    path('csrf/',          CsrfTokenView.as_view(),          name='csrf-token'),
    path('otp/send/',      SendOTPView.as_view(),            name='otp-send'),
    path('otp/verify/',    VerifyOTPView.as_view(),          name='otp-verify'),
    path('token/refresh/', CookieTokenRefreshView.as_view(), name='token-refresh'),
    path('me/',            MeView.as_view(),                 name='me'),
    path('link-token/exchange/', views_link.LinkTokenExchangeView.as_view(), name='link-token-exchange'),  # FBG-014
    path('me/notification-preferences/', NotificationPreferencesView.as_view(), name='notification-preferences'),
    path('me/email/send-code/', EmailCodeRequestView.as_view(), name='email-send-code'),
    path('me/email/verify/',    EmailCodeConfirmView.as_view(), name='email-verify'),
    path('sessions/',           AuthSessionsView.as_view(),  name='auth-sessions'),          # FBG-080
    path('sessions/<uuid:pk>/', AuthSessionView.as_view(),   name='auth-session'),
    path('logout/',        LogoutView.as_view(),             name='logout'),
    path('users/',         UserCollectionView.as_view(),     name='user-list'),
    path('users/<uuid:pk>/', UserDetailView.as_view(),       name='user-detail'),
    # FBG-021 / FBG-039: platform user management
    path('users/<uuid:pk>/mfa-reset/',     UserMfaResetView.as_view(),   name='user-mfa-reset'),
    path('users/<uuid:pk>/deactivate/',    UserDeactivateView.as_view(), name='user-deactivate'),
    path('users/<uuid:pk>/reactivate/',    UserReactivateView.as_view(), name='user-reactivate'),
    path('users/<uuid:pk>/platform-role/', PlatformRoleView.as_view(),   name='user-platform-role'),
    # Password auth
    path('login/',                      PasswordLoginView.as_view(),        name='password-login'),
    path('registration/verify-otp/',    RegistrationOTPVerifyView.as_view(), name='registration-verify-otp'),
    path('password/reset/request/',     PasswordResetRequestView.as_view(),  name='password-reset-request'),
    path('password/reset/confirm/',     PasswordResetConfirmView.as_view(),  name='password-reset-confirm'),
    path('password/change/',            PasswordChangeView.as_view(),        name='password-change'),
]