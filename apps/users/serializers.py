import re
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from .models import User, _PK_CNIC_RE

_E164_RE = re.compile(r'^\+\d{7,15}$')


CODE_CHANNEL_CHOICES = [('whatsapp', 'WhatsApp'), ('email', 'Email')]


def _channel():
    return serializers.ChoiceField(choices=CODE_CHANNEL_CHOICES, required=False, default='whatsapp',
                                   help_text='How the code is sent; `email` needs a verified address')


class SendOTPSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    channel = _channel()

    def validate_phone(self, value):
        v = value.strip().replace(' ', '').replace('-', '')
        if not v.startswith('+'):
            v = '+' + v
        if not _E164_RE.match(v):
            raise serializers.ValidationError(
                'Phone must be in E.164 format, e.g. +923001234567.'
            )
        return v


class VerifyOTPSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    code  = serializers.CharField(max_length=6, min_length=6)
    channel = _channel()

    def validate_phone(self, value):
        v = value.strip().replace(' ', '').replace('-', '')
        if not v.startswith('+'):
            v = '+' + v
        return v


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model  = User
        fields = ('id', 'phone', 'name', 'email', 'role', 'is_filer',
                  'ntn', 'cnic', 'last_active', 'created_at', 'is_phone_verified')
        read_only_fields = ('id', 'phone', 'role', 'last_active', 'created_at')
        extra_kwargs = {'is_phone_verified': {'read_only': True}}

    def validate_cnic(self, value):
        """FBG-081: the model's rule (``User.clean``), which a ModelSerializer does not run."""
        value = (value or '').strip() or None
        phone = str(getattr(self.instance, 'phone', '') or '')
        if value and phone.startswith(('+92', '03')) and not _PK_CNIC_RE.match(value):
            raise serializers.ValidationError('Pakistan CNIC must be in the format XXXXX-XXXXXXX-X')
        return value


class UserListSerializer(serializers.ModelSerializer):
    date_joined = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model  = User
        fields = ('id', 'phone', 'name', 'email', 'role', 'is_active',
                  'date_joined', 'last_active', 'ntn', 'cnic', 'is_filer', 'platform_role', 'mfa_enabled')
        # FBG-021: platform_role changes only through PATCH auth/users/{id}/platform-role/ (super admin, audited)
        read_only_fields = ('id', 'phone', 'date_joined', 'last_active', 'platform_role', 'mfa_enabled')


class UserAdminListSerializer(serializers.ModelSerializer):
    """FBG-106: list rows without national ID or tax fields (the detail has them, one account at a time)."""
    date_joined = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model  = User
        fields = ('id', 'phone', 'name', 'email', 'role', 'is_active', 'date_joined', 'last_active',
                  'platform_role', 'mfa_enabled')
        read_only_fields = fields


class UserCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model  = User
        fields = ('phone', 'name', 'email', 'role')

    def validate_phone(self, value):
        v = value.strip().replace(' ', '').replace('-', '')
        if not v.startswith('+'):
            v = '+' + v
        if not _E164_RE.match(v):
            raise serializers.ValidationError(
                'Phone must be in E.164 format, e.g. +923001234567.'
            )
        return v

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class PasswordLoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(max_length=254)   # phone (E.164) or email
    password   = serializers.CharField(write_only=True)


class PasswordResetRequestSerializer(serializers.Serializer):
    phone = serializers.RegexField(r'^\+\d{7,15}$')
    channel = _channel()


class PasswordResetConfirmSerializer(serializers.Serializer):
    phone        = serializers.RegexField(r'^\+\d{7,15}$')
    code         = serializers.CharField(min_length=6, max_length=6)
    new_password = serializers.CharField(write_only=True)
    channel      = _channel()

    def validate_new_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        return value


class EmailCodeRequestSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)


class EmailCodeConfirmSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=6, max_length=6)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password     = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        return value


class RegistrationOTPVerifySerializer(serializers.Serializer):
    phone = serializers.RegexField(r'^\+\d{7,15}$')
    code  = serializers.CharField(min_length=6, max_length=6)