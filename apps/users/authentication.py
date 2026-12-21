from rest_framework import exceptions
from rest_framework_simplejwt.authentication import JWTAuthentication


class JWTCookieOrHeaderAuthentication(JWTAuthentication):
    """
    Reads the access token from the 'access_token' httpOnly cookie first,
    enforcing CSRF validation for that path (mirrors SessionAuthentication).
    Falls back to the standard Authorization: Bearer <token> header, which
    is inherently CSRF-safe (cross-site scripts cannot set custom headers).
    """

    # T-1011: reject tokens that skipped the second factor (apps.users.mfa).
    mfa_strict = True

    def authenticate(self, request):
        result = self._authenticate(request)
        if result is None:
            return None
        user, token = result
        from .sessions import ended                           # FBG-080: signed out from another device
        if ended(token):
            raise exceptions.AuthenticationFailed('This session was signed out.', code='session_ended')
        from .link_tokens import path_allowed                # FBG-014: a link token opens one page only
        if not path_allowed(token, request.path):
            raise exceptions.AuthenticationFailed('This link only opens one page. Sign in to continue.',
                                                  code='link_scope')
        from .mfa import token_acceptable
        if not token_acceptable(user, token):
            if not self.mfa_strict:
                return None                                   # treated as anonymous
            raise exceptions.AuthenticationFailed('Multi-factor authentication required. Log in again.',
                                                  code='mfa_required')
        return result

    def _authenticate(self, request):
        raw_token = request.COOKIES.get('access_token')
        if raw_token:
            try:
                validated_token = self.get_validated_token(raw_token.encode())
                user = self.get_user(validated_token)
            except exceptions.AuthenticationFailed:
                raise
            except Exception:                                 # malformed cookie: try the header instead
                return super().authenticate(request)
            self._enforce_csrf(request)                       # KI-057: a failure is a 403, never swallowed
            return user, validated_token
        return super().authenticate(request)

    @staticmethod
    def _enforce_csrf(request):
        """Raise PermissionDenied if the CSRF check fails (as DRF's SessionAuthentication does).

        The middleware gets the Django ``HttpRequest`` (KI-057), so its safe-method rules and the test
        client's ``_dont_enforce_csrf_checks`` apply as for any Django view.
        """
        from django.middleware.csrf import CsrfViewMiddleware

        class _Check(CsrfViewMiddleware):
            def _reject(self, request, reason):
                return reason

        django_request = getattr(request, '_request', request)
        check = _Check(get_response=lambda r: None)
        check.process_request(django_request)
        reason = check.process_view(django_request, None, (), {})
        if reason:
            raise exceptions.PermissionDenied(f'CSRF Failed: {reason}')


class MfaLenientAuthentication(JWTCookieOrHeaderAuthentication):
    """For MFA enrolment endpoints: a token lacking the second factor counts as anonymous."""
    mfa_strict = False
