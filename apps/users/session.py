"""
Session bootstrap for ``GET/PATCH auth/me/`` (FBG-001, FBG-035).

The web app routes and renders from one call: every active membership (org,
role, type, market), the active one, the platform role, MFA state, the markets
the user moderates and the feature flags. All fields are additive to
``UserSerializer``, so older clients keep working.
"""
from __future__ import annotations

from zoneinfo import available_timezones

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .serializers import UserSerializer

SUPPORTED_LOCALES = ('en', 'ur', 'ar')


class MembershipSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    organization_id = serializers.UUIDField()
    organization_name = serializers.CharField()
    organization_slug = serializers.CharField()
    org_type = serializers.CharField()
    market = serializers.CharField(allow_null=True)
    country = serializers.CharField()
    role = serializers.CharField()
    employment_type = serializers.CharField()
    is_primary = serializers.BooleanField()
    is_active_organization = serializers.BooleanField()
    joined_at = serializers.DateTimeField()
    features = serializers.DictField(child=serializers.BooleanField())


def memberships_of(user, *, with_features: bool = True) -> list[dict]:
    """Every active membership of ``user``, primary first."""
    from apps.core.permissions import get_active_membership
    from apps.organizations.membership import primary_membership
    from apps.organizations.models import OrganizationMembership
    from apps.organizations.services import OrgConfigService

    rows = list(OrganizationMembership.objects.filter(user=user, is_active=True, organization__is_active=True)
                .select_related('organization').order_by('joined_at', 'pk'))
    primary = primary_membership(user)
    active = get_active_membership(user)
    out = []
    for m in rows:
        org = m.organization
        out.append({
            'id': m.pk, 'organization_id': org.pk, 'organization_name': org.name,
            'organization_slug': org.slug, 'org_type': org.org_type,
            'market': org.market_id, 'country': org.country,
            'role': m.role, 'employment_type': m.employment_type,
            'is_primary': primary is not None and primary.pk == m.pk,
            'is_active_organization': active is not None and active.pk == m.pk,
            'joined_at': m.joined_at,
            'features': OrgConfigService.get_features(org) if with_features else {},
        })
    out.sort(key=lambda r: not r['is_primary'])
    return out


class SessionSerializer(UserSerializer):
    """``auth/me/``: the user plus everything the web app needs to route (FBG-001)."""
    platform_role = serializers.CharField(read_only=True, allow_null=True)
    mfa_enabled = serializers.BooleanField(read_only=True)
    mfa_required = serializers.SerializerMethodField()
    email_verified = serializers.BooleanField(read_only=True)
    has_password = serializers.BooleanField(source='has_usable_password', read_only=True)
    memberships = serializers.SerializerMethodField()
    active_organization_id = serializers.SerializerMethodField()
    moderator_markets = serializers.SerializerMethodField()
    is_global_moderator = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()
    locale = serializers.CharField(required=False, allow_blank=True, max_length=5)
    time_zone = serializers.CharField(required=False, allow_blank=True, max_length=64)
    effective_time_zone = serializers.SerializerMethodField()

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + (
            'platform_role', 'mfa_enabled', 'mfa_required', 'email_verified', 'has_password', 'memberships', 'active_organization_id',
            'moderator_markets', 'is_global_moderator', 'features', 'locale', 'time_zone', 'effective_time_zone')
        read_only_fields = UserSerializer.Meta.read_only_fields + ('platform_role', 'mfa_enabled')

    def _memberships(self, user):
        cache = self.__dict__.setdefault('_mcache', {})
        if user.pk not in cache:
            cache[user.pk] = memberships_of(user)
        return cache[user.pk]

    def get_mfa_required(self, user) -> bool:
        from .mfa import is_required
        return is_required(user)

    @extend_schema_field(MembershipSummarySerializer(many=True))
    def get_memberships(self, user):
        return MembershipSummarySerializer(self._memberships(user), many=True).data

    def get_active_organization_id(self, user) -> str | None:
        row = next((m for m in self._memberships(user) if m['is_active_organization']), None)
        return str(row['organization_id']) if row else None

    def get_moderator_markets(self, user) -> list[str]:
        from apps.moderation.models import MarketModerator
        return sorted(MarketModerator.objects.filter(user=user).values_list('market_id', flat=True))

    def get_is_global_moderator(self, user) -> bool:
        from apps.moderation.services import MODERATOR_ROLES
        return user.role == 'admin' and user.platform_role in MODERATOR_ROLES

    def get_features(self, user) -> dict:
        from apps.config.services import SystemConfigService
        return SystemConfigService.get_features()

    def get_effective_time_zone(self, user) -> str:
        from apps.markets.services import user_timezone
        return str(user_timezone(user))

    def validate_locale(self, value):
        if value and value not in SUPPORTED_LOCALES:
            raise serializers.ValidationError(f'Use one of: {", ".join(SUPPORTED_LOCALES)}.')
        return value

    def validate_time_zone(self, value):
        if value and value not in available_timezones():
            raise serializers.ValidationError('Use an IANA time zone, e.g. Asia/Karachi.')
        return value
