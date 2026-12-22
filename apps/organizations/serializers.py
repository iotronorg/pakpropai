import re

from rest_framework import serializers

from apps.core.images import SanitizedImageField
from .models import Organization, OrganizationTheme


def _owner_attr(org, attr):
    owner = org.owner
    return getattr(owner, attr, None) if owner else None


class OrganizationListSerializer(serializers.ModelSerializer):
    """Minimal fields for list responses."""
    admin_phone    = serializers.SerializerMethodField()
    agent_count    = serializers.SerializerMethodField()
    lead_count     = serializers.SerializerMethodField()
    property_count = serializers.SerializerMethodField()

    class Meta:
        model  = Organization
        fields = (
            'id', 'name', 'slug', 'org_type', 'plan',
            'country', 'city', 'phone', 'email', 'website',
            'is_active', 'is_verified',
            'admin_phone',
            'agent_count', 'lead_count', 'property_count',
            'created_at',
        )

    @staticmethod
    def totals(organizations) -> dict:
        """Context: owners and counts of a page of organizations, one query each (QA-BE-060: was four per row)."""
        from django.db.models import Count
        from apps.agents.models import Agent
        from apps.leads.models import Lead
        from apps.properties.models import Property
        from .membership import owners_of

        def count(rows):
            return dict(rows.filter(organization__in=organizations).order_by().values('organization_id')
                        .annotate(n=Count('pk')).values_list('organization_id', 'n'))
        return {'owners': owners_of(organizations), 'agents': count(Agent.objects.filter(is_active=True)),
                'leads': count(Lead.objects.all()), 'properties': count(Property.objects.filter(is_active=True))}

    def get_admin_phone(self, obj) -> str | None:
        return getattr(self.context['owners'].get(obj.pk), 'phone', None)

    def get_agent_count(self, obj) -> int:
        return self.context['agents'].get(obj.pk, 0)

    def get_lead_count(self, obj) -> int:
        return self.context['leads'].get(obj.pk, 0)

    def get_property_count(self, obj) -> int:
        return self.context['properties'].get(obj.pk, 0)


class OrganizationDetailSerializer(serializers.ModelSerializer):
    """Full fields for detail / create / update."""
    logo = SanitizedImageField(required=False, allow_null=True, max_side=1024)   # T-1110
    admin_phone    = serializers.SerializerMethodField()
    admin_name     = serializers.SerializerMethodField()
    agent_count    = serializers.SerializerMethodField()
    lead_count     = serializers.SerializerMethodField()
    property_count = serializers.SerializerMethodField()

    class Meta:
        model  = Organization
        fields = (
            'id', 'name', 'slug', 'org_type', 'plan',
            'admin_user', 'admin_phone', 'admin_name',
            'phone', 'email', 'website', 'logo', 'brand_color',
            'country', 'language', 'measurement_system', 'city', 'address', 'license_number',
            'is_active', 'is_verified',
            'agent_count', 'lead_count', 'property_count',
            'created_at', 'updated_at',
        )
        read_only_fields = (
            'id', 'slug', 'admin_phone', 'admin_name',
            'agent_count', 'lead_count', 'property_count',
            'created_at', 'updated_at',
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        number = attrs.get('license_number')
        if number:                                     # T-5014: format per market (AE: ORN digits)
            from apps.markets.licensing import format_problem
            country = attrs.get('country') or getattr(self.instance, 'country', '')
            if (msg := format_problem(country, 'org', number)):
                raise serializers.ValidationError({'license_number': [msg]})
            attrs['license_number'] = number.strip()
        return attrs

    def get_agent_count(self, obj) -> int:
        from apps.agents.models import Agent
        return Agent.objects.filter(organization=obj, is_active=True).count()

    def get_lead_count(self, obj) -> int:
        from apps.leads.models import Lead
        return Lead.objects.filter(organization=obj).count()

    def get_property_count(self, obj) -> int:
        from apps.properties.models import Property
        return Property.objects.filter(organization=obj, is_active=True).count()

    def get_admin_phone(self, obj) -> str | None:
        return _owner_attr(obj, 'phone')

    def get_admin_name(self, obj) -> str | None:
        return _owner_attr(obj, 'name')

    def to_representation(self, obj):
        data = super().to_representation(obj)
        owner = obj.owner                         # T-1032b: owner membership, not the projection
        data['admin_user'] = str(owner.pk) if owner else None
        return data

    # T-1032b: ``admin_user`` input sets the owner membership via the service.
    def create(self, validated_data):
        owner = validated_data.pop('admin_user', None)
        org = super().create(validated_data)
        if owner is not None:
            from .membership import set_owner
            set_owner(org, owner)
        return org

    def update(self, instance, validated_data):
        has_owner = 'admin_user' in validated_data
        owner = validated_data.pop('admin_user', None)
        org = super().update(instance, validated_data)
        if has_owner and getattr(owner, 'pk', None) != getattr(org.owner, 'pk', None):
            from .membership import set_owner
            set_owner(org, owner)
        return org

    def validate_admin_user(self, user):
        from apps.users.models import User
        if user and user.role not in (User.Role.DEVELOPER, User.Role.ADMIN):
            raise serializers.ValidationError(
                "admin_user must have role 'developer' or 'admin'."
            )
        return user


class OrganizationSelfSerializer(OrganizationDetailSerializer):
    """
    What an organization's owners and admins may change about it (FBG-073). Billing, status,
    type, market and ownership belong to the platform (or to their own flows) and are read only.
    """
    class Meta(OrganizationDetailSerializer.Meta):
        read_only_fields = OrganizationDetailSerializer.Meta.read_only_fields + (
            'plan', 'org_type', 'country', 'is_active', 'is_verified', 'admin_user')


_E164_RE = re.compile(r'^\+\d{7,15}$')


class OrgRegistrationSerializer(serializers.Serializer):
    """Public self-service org signup — no authentication required."""
    org_name   = serializers.CharField(max_length=200)
    org_type   = serializers.ChoiceField(choices=Organization.OrgType.choices)
    country    = serializers.CharField(max_length=2, min_length=2)
    admin_name = serializers.CharField(max_length=200)
    phone      = serializers.CharField(max_length=20)
    email      = serializers.EmailField()
    password   = serializers.CharField(min_length=8, write_only=True)

    def validate_phone(self, value):
        if not _E164_RE.match(value):
            raise serializers.ValidationError(
                'Phone must be in E.164 format, e.g. +441234567890.'
            )
        from apps.users.models import User
        if User.objects.filter(phone=value).exists():
            raise serializers.ValidationError('An account with this phone already exists.')
        return value

    def validate_email(self, value):
        from apps.users.models import User
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('An account with this email already exists.')
        return value

    def validate_country(self, value):
        return value.upper()

    def validate(self, attrs):
        # FBG-087: the same password rules as agent sign-up and password reset.
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        from apps.users.models import User
        probe = User(phone=attrs.get('phone', ''), email=attrs.get('email', ''), name=attrs.get('admin_name', ''))
        try:
            validate_password(attrs.get('password', ''), user=probe)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({'password': list(exc.messages)})
        return attrs


class OrgRegistrationOTPVerifySerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    code  = serializers.CharField(max_length=10)


class OrganizationThemeSerializer(serializers.ModelSerializer):
    class Meta:
        model  = OrganizationTheme
        fields = ('primary_color', 'secondary_color', 'accent_color', 'logo_url', 'updated_at')
        read_only_fields = ('updated_at',)


# ── Members / ownership API (schema documentation, T-1032a) ──────────────────
from .models import OrganizationMembership as _M  # noqa: E402


class OrgMemberSerializer(serializers.Serializer):
    id              = serializers.CharField()
    user_id         = serializers.CharField()
    user_phone      = serializers.CharField(allow_null=True, help_text='null for staff below org admin (FBG-037)')
    user_name       = serializers.CharField(allow_null=True)
    agent_id        = serializers.IntegerField(allow_null=True)
    role            = serializers.ChoiceField(choices=_M.Role.choices)
    employment_type = serializers.ChoiceField(choices=_M.EmploymentType.choices)
    is_active       = serializers.BooleanField()
    joined_at       = serializers.DateTimeField()


class OrgMemberInviteSerializer(serializers.Serializer):
    phone           = serializers.CharField(help_text='Phone of an existing user (E.164)')
    role            = serializers.ChoiceField(choices=_M.Role.choices, required=False,
                                              help_text='Default agent. owner is never grantable; '
                                                        'org_admin is owner-only.')
    employment_type = serializers.ChoiceField(choices=_M.EmploymentType.choices, required=False)


class OrgInviteSerializer(serializers.ModelSerializer):
    """Invitation (T-1032c). ``status`` reads ``expired`` once past ``expires_at``."""
    organization_id   = serializers.CharField(source='organization.id', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    invitee_phone     = serializers.CharField(source='phone', read_only=True)
    invited_by_name   = serializers.CharField(source='invited_by.name', read_only=True, allow_null=True,
                                              default=None)
    status            = serializers.SerializerMethodField()

    class Meta:
        from .models import OrganizationInvite
        model  = OrganizationInvite
        fields = ('id', 'organization_id', 'organization_name', 'invitee_phone', 'invited_by_name',
                  'role', 'employment_type', 'status', 'created_at', 'expires_at', 'responded_at')
        read_only_fields = fields

    def get_status(self, obj) -> str:
        if obj.status == obj.Status.PENDING and not obj.is_open:
            return obj.Status.EXPIRED
        return obj.status


class OrgInviteResponseSerializer(serializers.Serializer):
    invite     = OrgInviteSerializer()
    membership = OrgMemberSerializer(allow_null=True)


class OrgMemberUpdateSerializer(serializers.Serializer):
    role            = serializers.ChoiceField(choices=_M.Role.choices,
                                              help_text='owner is not allowed; use ownership transfer.')
    employment_type = serializers.ChoiceField(choices=_M.EmploymentType.choices, required=False)


class OwnershipTransferRequestSerializer(serializers.Serializer):
    membership_id = serializers.IntegerField(help_text='Active org_admin membership of the org')


class OwnershipTransferResponseSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    owner           = OrgMemberSerializer()
