import re
import uuid
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from apps.core.crypto import EncryptedTextField
from django.utils import timezone

_phone_validator = RegexValidator(
    regex=r'^\+[0-9]{7,15}$',
    message='Phone must be in E.164 format: + followed by 7–15 digits, e.g. +923001234567.',
)

_PK_CNIC_RE = re.compile(r'^\d{5}-\d{7}-\d$')


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, password=None, **extra_fields):
        if not phone:
            raise ValueError('Phone number is required')
        user = self.model(phone=phone, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra_fields):
        # The web app and API decide access by role + platform_role, not by is_superuser: without these
        # the account is a client and never sees the platform console.
        extra_fields.setdefault('role', 'admin')
        extra_fields.setdefault('platform_role', 'super_admin')
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        return self.create_user(phone, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):

    class Role(models.TextChoices):
        CLIENT    = 'client',    'Client'
        AGENT     = 'agent',     'Agent'
        DEVELOPER = 'developer', 'Developer'
        ADMIN     = 'admin',     'Admin'

    class PlatformRole(models.TextChoices):
        SUPER_ADMIN      = 'super_admin',      'Super Admin'
        OPS_ADMIN        = 'ops_admin',        'Operations Admin'
        AI_ADMIN         = 'ai_admin',         'AI Admin'
        COMPLIANCE_ADMIN = 'compliance_admin', 'Compliance Admin'
        BILLING_ADMIN    = 'billing_admin',    'Billing Admin'
        SUPPORT_ADMIN    = 'support_admin',    'Support Admin'

    id        = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone     = models.CharField(max_length=20, unique=True, db_index=True, validators=[_phone_validator])
    name      = models.CharField(max_length=200, blank=True, null=True)
    email     = models.EmailField(blank=True)
    # The address the person proved with a code. Codes are emailed only while it is still ``email``
    # (``email_verified``), so changing the address anywhere ends the verification.
    verified_email = models.EmailField(blank=True, default='', db_default='')
    role      = models.CharField(max_length=20, choices=Role.choices, default=Role.CLIENT)
    platform_role = models.CharField(
        max_length=30,
        choices=PlatformRole.choices,
        blank=True,
        null=True,
        help_text='Platform-level sub-role. Only set for role=admin users.',
    )
    is_filer  = models.BooleanField(default=False)
    ntn       = EncryptedTextField(blank=True, null=True)      # an individual's NTN is their CNIC
    cnic      = EncryptedTextField(blank=True, null=True,
                    help_text='National ID number (format varies by country)')
    is_active = models.BooleanField(default=True)
    is_staff  = models.BooleanField(default=False)
    is_phone_verified = models.BooleanField(default=False)
    # T-1011: a confirmed TOTP device exists (denormalised so token checks need no join).
    mfa_enabled = models.BooleanField(default=False, db_default=False)
    # FBG-035: the person's own language and IANA time zone ('' = follow the active org/market).
    locale    = models.CharField(max_length=5, blank=True, default='', db_default='')
    time_zone = models.CharField(max_length=64, blank=True, default='', db_default='')
    last_active = models.DateTimeField(null=True, blank=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        db_table = 'users'

    @property
    def email_verified(self) -> bool:
        return bool(self.email) and self.email.lower() == self.verified_email.lower()

    def clean(self):
        # Validate CNIC only for Pakistani phone numbers (prefix +92 or 03).
        # For other markets, any national ID format is accepted.
        if self.cnic and (
            str(self.phone).startswith('+92') or str(self.phone).startswith('03')
        ):
            if not _PK_CNIC_RE.match(self.cnic):
                raise ValidationError({'cnic': 'Pakistan CNIC must be in the format XXXXX-XXXXXXX-X'})

        # Validate platform_role: only set for admin users
        if self.platform_role and self.role != 'admin':
            raise ValidationError({'platform_role': 'platform_role may only be set for admin users.'})

    def __str__(self):
        return f"{self.phone} ({self.role})"


class OTPCode(models.Model):
    class Purpose(models.TextChoices):
        OTP_LOGIN           = 'otp_login',           'OTP Login'
        REGISTRATION_VERIFY = 'registration_verify', 'Registration Verify'
        PASSWORD_RESET      = 'password_reset',      'Password Reset'
        # Emailed codes have their own purposes: they never prove the phone number.
        EMAIL_LOGIN          = 'email_login',          'Login code by email'
        EMAIL_PASSWORD_RESET = 'email_password_reset', 'Password reset code by email'
        EMAIL_VERIFY         = 'email_verify',         'Email address verification'

    phone      = models.CharField(max_length=20, db_index=True)
    # T-1010 / KI-016: only a keyed HMAC of the code is stored, never the code.
    # The plaintext exists only on the in-memory instance returned by
    # ``OTPService.issue()`` (``otp.code``) so it can be delivered once.
    code_hash  = models.CharField(max_length=64, default='')
    purpose    = models.CharField(
        max_length=30,
        choices=Purpose.choices,
        default=Purpose.OTP_LOGIN,
    )
    is_used    = models.BooleanField(default=False)
    attempts   = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    MAX_ATTEMPTS = 5          # wrong or right, each check spends one (OTPService.verify)

    class Meta:
        db_table = 'otp_codes'
        ordering = ['-created_at']

    def is_valid(self):
        return (
            not self.is_used
            and self.attempts < self.MAX_ATTEMPTS
            and timezone.now() < self.expires_at
        )

    @staticmethod
    def hash_code(phone: str, purpose: str, code: str, bind: str = '') -> str:
        """Keyed HMAC-SHA256 bound to phone + purpose, and to ``bind`` (the address an email code
        was sent to) when given (key: FIELD_HASH_KEY / encryption key)."""
        from apps.core.crypto import blind_index
        return blind_index(f'otp:v1:{purpose}:{phone}:{code}' + (f':{bind.lower()}' if bind else ''))

    def set_code(self, code: str, bind: str = '') -> None:
        """Store the hash and keep the plaintext on this instance only (for delivery)."""
        self.code = code
        self.code_hash = self.hash_code(self.phone, self.purpose, code, bind)

    def check_code(self, code: str, bind: str = '') -> bool:
        import hmac
        if not code or not self.code_hash:
            return False
        return hmac.compare_digest(self.code_hash, self.hash_code(self.phone, self.purpose, str(code), bind))

    def __str__(self):
        return f"OTP for {self.phone} — used={self.is_used}"


class MFADevice(models.Model):
    """TOTP authenticator (T-1011, ADR-026). One per user; the secret is encrypted at rest."""
    user             = models.OneToOneField(User, on_delete=models.CASCADE, related_name='mfa_device')
    secret           = EncryptedTextField(help_text='Base32 TOTP secret (RFC 6238)')
    confirmed_at     = models.DateTimeField(null=True, blank=True)
    # Highest 30-second step accepted: a code is usable once (no replay).
    last_used_step   = models.BigIntegerField(default=0)
    # UX-J12: moving to a new phone. ``secret`` keeps working until the new one gives its first code.
    pending_secret   = EncryptedTextField(null=True, blank=True, help_text='Secret of a new phone waiting for its first code')
    pending_at       = models.DateTimeField(null=True, blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'user_mfa_devices'

    def __str__(self):
        return f"MFA {self.user_id} ({'confirmed' if self.confirmed_at else 'pending'})"


class MFARecoveryCode(models.Model):
    """Single-use recovery code; only a keyed HMAC is stored (T-1011)."""
    user       = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mfa_recovery_codes')
    code_hash  = models.CharField(max_length=64)
    used_at    = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'user_mfa_recovery_codes'
        indexes  = [models.Index(fields=['user', 'code_hash'], name='mfa_recovery_lookup_idx')]


class UserSession(models.Model):
    """One sign-in on one device (FBG-080); ``apps.users.sessions``. Holds no token."""
    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user         = models.ForeignKey(User, on_delete=models.CASCADE, related_name='auth_sessions')
    jti          = models.CharField(max_length=255, unique=True, help_text='Id of the current refresh token')
    user_agent   = models.CharField(max_length=300, blank=True, default='')
    ip           = models.GenericIPAddressField(null=True, blank=True)
    created_at   = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(default=timezone.now)
    expires_at   = models.DateTimeField()
    ended_at     = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'user_sessions'
        indexes  = [models.Index(fields=['user', 'expires_at'], name='user_sessions_live_idx')]
