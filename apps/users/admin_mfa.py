"""Django admin login with the second factor (T-1011) and an attempt limit (QA-BE-039).

Installed in UsersConfig.ready(). ``/admin/login/`` is outside ``/api/``: the API's login throttles and the
address block do not reach it, so the form counts its own failures.
"""
import hashlib

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.cache import cache

from . import mfa

#: Wrong sign-ins (password or code) allowed per account, and per client address, in WINDOW_SECONDS.
ACCOUNT_LIMIT = 10
ADDRESS_LIMIT = 30
WINDOW_SECONDS = 15 * 60
LIMITED_MESSAGE = 'Too many sign-in attempts. Try again in 15 minutes.'


def _counters(form) -> list[tuple[str, int]]:
    """(cache key, limit) for the submitted account and the client's address. No phone number in a key."""
    from apps.core.client_ip import client_ip
    name = (form.data.get('username') or '').strip()
    out = [('admin-login:acct:' + hashlib.sha256(name.encode()).hexdigest()[:32], ACCOUNT_LIMIT)]
    ip = client_ip(form.request) if form.request is not None else ''
    if ip:
        out.append((f'admin-login:ip:{ip}', ADDRESS_LIMIT))
    return out


def _over_limit(form) -> bool:
    return any(int(cache.get(key) or 0) >= limit for key, limit in _counters(form))


def _count_failure(form) -> None:
    for key, _limit in _counters(form):
        if not cache.add(key, 1, WINDOW_SECONDS):
            try:
                cache.incr(key)
            except ValueError:                              # expired between add and incr
                cache.add(key, 1, WINDOW_SECONDS)


class MfaAdminAuthenticationForm(AdminAuthenticationForm):
    otp_code = forms.CharField(
        label='Authenticator code', required=False, max_length=20,
        widget=forms.TextInput(attrs={'autocomplete': 'one-time-code', 'inputmode': 'numeric'}),
        help_text='6-digit code from your authenticator app, or a recovery code.')

    def clean(self):
        # At the limit, refuse before the password is checked: the same answer for a right and a wrong one.
        if _over_limit(self):
            raise forms.ValidationError(LIMITED_MESSAGE, code='too_many_attempts')
        try:
            cleaned = super().clean()
        except forms.ValidationError:
            _count_failure(self)
            raise
        # A right sign-in clears the account's count (the address keeps its own).
        cache.delete(_counters(self)[0][0])
        return cleaned

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)          # active + is_staff
        if user.mfa_enabled:
            code = (self.cleaned_data.get('otp_code') or '').strip()
            if not code:
                raise forms.ValidationError('Enter the code from your authenticator app.',
                                            code='mfa_required')
            try:
                mfa.verify_code(user, code)
            except mfa.MFAError as exc:
                raise forms.ValidationError(str(exc), code='mfa_invalid') from None
        elif settings.MFA_ENFORCE:
            raise forms.ValidationError(
                'Multi-factor authentication is required. Set it up in the app '
                '(Account → Security), then log in here.', code='mfa_enrollment_required')
