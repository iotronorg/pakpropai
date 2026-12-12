import re
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from .models import Agent
from apps.core.images import SanitizedImageField
from apps.organizations.models import Organization


# FBG-157: names agents and managers have typed (``Agent.languages`` held names before) → ISO 639 codes.
LANGUAGE_CODES = {
    'english': 'en', 'urdu': 'ur', 'roman urdu': 'ur', 'arabic': 'ar', 'punjabi': 'pa', 'pashto': 'ps',
    'sindhi': 'sd', 'balochi': 'bal', 'saraiki': 'skr', 'hindi': 'hi', 'persian': 'fa', 'farsi': 'fa',
    'french': 'fr', 'spanish': 'es', 'chinese': 'zh', 'mandarin': 'zh', 'russian': 'ru', 'tagalog': 'tl',
    'malayalam': 'ml', 'bengali': 'bn', 'turkish': 'tr', 'german': 'de', 'italian': 'it', 'portuguese': 'pt',
}


class AgentSerializer(serializers.ModelSerializer):
    # T-1110: re-encoded (EXIF/GPS stripped), size-checked, renamed.
    profile_photo = SanitizedImageField(required=False, allow_null=True, max_side=1024)
    user_phone = serializers.CharField(source='user.phone', read_only=True, allow_null=True)
    user_email = serializers.CharField(source='user.email', read_only=True, allow_null=True)
    organization_name = serializers.CharField(
        source='organization.name', read_only=True, allow_null=True, default=None
    )
    # FBG-157: language codes (ISO 639-1, e.g. en, ur, ar) and years in the trade.
    languages = serializers.ListField(child=serializers.CharField(max_length=40), max_length=10, required=False,
                                      help_text='ISO 639 codes, e.g. ["en", "ur", "ar"]; known names are saved as codes')
    years_experience = serializers.IntegerField(min_value=0, max_value=70, required=False)

    class Meta:
        model = Agent
        fields = (
            'id', 'name', 'agent_type', 'employment_type', 'phone', 'whatsapp_number', 'email',
            'company_name', 'designation', 'bio',
            'specializations', 'cities', 'areas', 'primary_city',
            'license_number',
            'languages', 'years_experience',                                    # FBG-157
            'is_verified', 'is_active', 'is_featured',
            'availability_status',
            'registration_status', 'rejection_reason',
            'total_leads', 'total_listings', 'closed_deals', 'rating',
            'user_phone', 'user_email',
            'organization', 'organization_name',
            'profile_photo',
            'joined_at', 'updated_at',
        )
        read_only_fields = (
            'id', 'is_verified', 'total_leads', 'total_listings',
            'closed_deals', 'rating', 'user_phone', 'user_email',
            'organization_name',
            'joined_at', 'updated_at',
            'registration_status', 'rejection_reason',
        )

    def validate_languages(self, value):
        import re
        out = []
        for item in value:
            text = ' '.join(str(item).split()).lower()
            code = LANGUAGE_CODES.get(text, text)
            if not re.fullmatch(r'[a-z]{2,3}', code):
                raise serializers.ValidationError(f'"{item}" is not a language code (ISO 639, e.g. en, ur, ar).',
                                                  code='invalid_language')
            if code not in out:
                out.append(code)
        return out

    def validate_license_number(self, value):
        """FBG-078: the number the listing check reads (AE: BRN), in the format of the agent's market."""
        value = (value or '').strip()
        from apps.markets.licensing import format_problem
        org = getattr(self.instance, 'organization', None)
        if value and org is not None and (msg := format_problem(org.market_id or org.country, 'agent', value)):
            raise serializers.ValidationError(msg)
        return value


# KI-145: national and tax ids are personal data. Only the agent themself (``agents/me/``) and platform
# admins (``AgentAdminSerializer``) read or write them; every other agent response leaves them out.
IDENTITY_FIELDS = ('national_id_number', 'tax_id_number')


class AgentSelfSerializer(AgentSerializer):
    """
    ``agents/me/`` (FBG-079): an agent edits their own descriptive fields. Organization, employment,
    featured, active and type are set by the organization/admin flows; availability has its own
    endpoint (``agents/me/availability/``). Sent anyway, these are ignored.
    """
    class Meta(AgentSerializer.Meta):
        fields = AgentSerializer.Meta.fields + IDENTITY_FIELDS
        read_only_fields = AgentSerializer.Meta.read_only_fields + (
            'organization', 'agent_type', 'employment_type', 'is_active', 'is_featured', 'availability_status')


class AgentRegistrationSerializer(serializers.Serializer):
    """Public endpoint — creates a User + Agent in a single transaction."""

    # Auth account
    phone = serializers.CharField(max_length=20)
    name  = serializers.CharField(max_length=200)

    # Profile
    agent_type       = serializers.ChoiceField(choices=Agent.AgentType.choices, default=Agent.AgentType.INDIVIDUAL)
    email            = serializers.EmailField(required=False, allow_blank=True, default='')
    whatsapp_number  = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    company_name     = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    designation      = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    license_number   = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    years_experience = serializers.IntegerField(min_value=0, required=False, default=0)
    bio              = serializers.CharField(required=False, allow_blank=True, default='')
    primary_city     = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    cities           = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    areas            = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    specializations  = serializers.ListField(child=serializers.CharField(), required=False, default=list)

    # Auth credentials
    password = serializers.CharField(write_only=True, min_length=8)

    # Optional: link to an Organization at registration time
    organization = serializers.PrimaryKeyRelatedField(
        queryset=Organization.objects.filter(is_active=True),
        required=False,
        allow_null=True,
        default=None,
    )

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        return value

    def validate_phone(self, value):
        from apps.users.models import User
        if not re.match(r'^\+\d{7,15}$', value):
            raise serializers.ValidationError("Phone must be in E.164 format (e.g. +12025550123).")
        if User.objects.filter(phone=value).exists():
            raise serializers.ValidationError("An account with this phone number already exists.")
        if Agent.objects.filter(phone=value).exists():
            raise serializers.ValidationError("An agent profile with this phone number already exists.")
        return value

    @transaction.atomic
    def create(self, validated_data):
        from apps.users.models import User
        from apps.users.services import OTPService
        from apps.notifications.delivery import enqueue_otp

        phone    = validated_data['phone']
        name     = validated_data['name']
        password = validated_data.pop('password')

        user = User.objects.create_user(
            phone=phone,
            name=name,
            role=User.Role.AGENT,
            is_active=False,   # locked until approved
            password=password,
        )

        org = validated_data.get('organization')
        agent = Agent.objects.create(
            user=user,
            name=name,
            phone=phone,
            agent_type=validated_data['agent_type'],
            employment_type=(
                Agent.EmploymentType.INTERNAL if org else Agent.EmploymentType.FREELANCE
            ),
            email=validated_data.get('email', ''),
            whatsapp_number=validated_data.get('whatsapp_number', ''),
            company_name=validated_data.get('company_name', ''),
            designation=validated_data.get('designation', ''),
            license_number=validated_data.get('license_number', ''),
            years_experience=validated_data.get('years_experience', 0),
            bio=validated_data.get('bio', ''),
            primary_city=validated_data.get('primary_city', ''),
            cities=validated_data.get('cities', []),
            areas=validated_data.get('areas', []),
            specializations=validated_data.get('specializations', []),
            organization=org,
            registration_status=Agent.RegistrationStatus.PENDING,
            is_verified=False,
            is_active=False,
        )

        otp = OTPService.issue(phone, purpose='registration_verify')
        enqueue_otp(otp)  # outbox row commits with the agent; dispatched on commit

        return agent


class OrgApplicationSerializer(serializers.ModelSerializer):
    """FBG-175: an agent application as an organization's owner/org admin sees it (no identity numbers, KI-145)."""
    applied_at = serializers.DateTimeField(source='joined_at', read_only=True)

    class Meta:
        model = Agent
        fields = ('id', 'name', 'phone', 'email', 'agent_type', 'employment_type', 'license_number',
                  'years_experience', 'primary_city', 'cities', 'areas', 'specializations', 'bio',
                  'registration_status', 'applied_at')
        read_only_fields = fields


class OrgApplicationRejectSerializer(serializers.Serializer):
    rejection_reason = serializers.CharField(max_length=500)


class OrgApplicationApproveResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
    member_id = serializers.CharField(allow_null=True)
