import secrets
import string
from datetime import timedelta
from django.db.models import F
from django.utils import timezone
from .models import OTPCode, User


class OTPService:

    OTP_LENGTH   = 6
    OTP_LIFETIME = timedelta(minutes=5)
    MAX_PER_HOUR = 10

    @classmethod
    def generate_code(cls) -> str:
        return ''.join(secrets.choice(string.digits) for _ in range(cls.OTP_LENGTH))

    @classmethod
    def issue(cls, phone: str, purpose: str = 'otp_login', bind: str = '') -> OTPCode:
        recent = OTPCode.objects.filter(
            phone=phone,
            purpose=purpose,
            created_at__gte=timezone.now() - timedelta(hours=1),
        ).count()
        if recent >= cls.MAX_PER_HOUR:
            raise ValueError('Too many OTP requests. Try again in an hour.')

        otp = OTPCode(
            phone=phone,
            purpose=purpose,
            expires_at=timezone.now() + cls.OTP_LIFETIME,
        )
        otp.set_code(cls.generate_code(), bind)  # plaintext stays on `otp.code` only
        otp.save()
        return otp

    @classmethod
    def verify(cls, phone: str, code: str, purpose: str = 'otp_login', bind: str = '') -> OTPCode:
        """Validate OTP, mark used, return the OTPCode object."""
        otp = (
            OTPCode.objects
            .filter(phone=phone, is_used=False, purpose=purpose)
            .order_by('-created_at')
            .first()
        )
        if not otp:
            raise ValueError('No OTP found. Request a new one.')
        if not otp.is_valid():
            raise ValueError('OTP expired or too many attempts.')
        # QA-BE-002: every check spends one attempt in a single conditional UPDATE, before the code is
        # compared. Reading ``attempts`` and adding one later let parallel guesses all pass the limit.
        live = OTPCode.objects.filter(pk=otp.pk, is_used=False, attempts__lt=OTPCode.MAX_ATTEMPTS,
                                      expires_at__gt=timezone.now())
        if not live.update(attempts=F('attempts') + 1):
            raise ValueError('OTP expired or too many attempts.')
        if not otp.check_code(code, bind):
            raise ValueError('Invalid OTP code.')
        # Single use: of two requests with the right code, only one marks it used.
        if not OTPCode.objects.filter(pk=otp.pk, is_used=False).update(is_used=True):
            raise ValueError('OTP expired or too many attempts.')
        otp.is_used = True
        return otp

    @classmethod
    def verify_login(cls, phone: str, code: str) -> User:
        """OTP login: validate OTP, auto-create user if new (backward compat)."""
        cls.verify(phone, code, purpose='otp_login')
        user, _ = User.objects.get_or_create(phone=phone, defaults={'is_active': True})
        user.last_active = timezone.now()
        user.save(update_fields=['last_active'])
        return user


class EmailCodeService:
    """
    Codes by email, the backup for WhatsApp. They go only to an address the person proved
    (``User.email_verified``), and stop working when the address changes.
    """

    @staticmethod
    def available() -> bool:
        from django.conf import settings
        return bool(settings.EMAIL_HOST)

    @staticmethod
    def _recipient(phone: str) -> User | None:
        user = User.objects.filter(phone=phone, is_active=True).first()
        return user if user and user.email_verified else None

    @classmethod
    def send(cls, phone: str, purpose: str) -> None:
        """Email a code if the account can get one. Silent otherwise: callers must not reveal which."""
        user = cls._recipient(phone)
        if user is None:
            return
        try:
            cls.issue_to(user, purpose)
        except ValueError:
            pass                                   # hourly limit: saying so would reveal the account

    @staticmethod
    def issue_to(user: User, purpose: str) -> None:
        from django.db import transaction
        from apps.notifications.delivery import enqueue_email_otp
        with transaction.atomic():
            enqueue_email_otp(OTPService.issue(user.phone, purpose=purpose, bind=user.email), user)

    @classmethod
    def verify(cls, phone: str, code: str, purpose: str) -> User:
        user = cls._recipient(phone)
        if user is None:
            raise ValueError('Invalid OTP code.')
        OTPService.verify(phone, code, purpose=purpose, bind=user.email)
        return user
