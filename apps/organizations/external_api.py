"""
External Developer API — key management + tenant-scoped data endpoints.

Authentication: ApiKeyAuthentication (Bearer rtk_… or X-API-Key header)
Authorization:  HasApiKeyScope + cross-org object isolation

Key management endpoints use the standard JWT auth (owners and org admins, FBG-172).
Data endpoints use ApiKeyAuthentication exclusively.
"""
import logging

from rest_framework import serializers, status
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.core.errors import ApiError

from . import openapi as API

security_logger = logging.getLogger('security.api_keys')


# ── DRF Authentication ─────────────────────────────────────────────────────────

class ApiKeyAuthentication(BaseAuthentication):
    """
    DRF auth class for external API tokens.

    Accepts:
      Authorization: Bearer rtk_<prefix>_<secret>
      X-API-Key: rtk_<prefix>_<secret>

    On success returns (org.owner, api_key_instance).
    Returns None (defers to next authenticator) when no rtk_ token is present.
    Raises AuthenticationFailed for malformed or invalid tokens.
    """

    def authenticate(self, request):
        raw_token = self._extract(request)
        if raw_token is None:
            return None

        from apps.organizations.api_keys import ApiKeyManager
        api_key = ApiKeyManager.authenticate(raw_token)

        if api_key is None:
            raise AuthenticationFailed(
                'Invalid or expired API key.',
                code='invalid_api_key',
            )

        if not api_key.organization.is_active:
            raise AuthenticationFailed(
                'Organization account is inactive.',
                code='org_inactive',
            )

        return (api_key.organization.owner, api_key)

    def authenticate_header(self, request):
        return 'Bearer realm="RealTron External API"'

    @staticmethod
    def _extract(request) -> str | None:
        auth_header = request.META.get('HTTP_AUTHORIZATION', '')
        if auth_header.startswith('Bearer rtk_'):
            return auth_header[7:]
        x_api_key = request.META.get('HTTP_X_API_KEY', '')
        if x_api_key.startswith('rtk_'):
            return x_api_key
        return None


# ── DRF Permission ─────────────────────────────────────────────────────────────

class HasApiKeyScope(BasePermission):
    """
    Two-phase permission:
      1. Scope check   — the API key must declare the required scope
      2. Object check  — the object must belong to the API key's organization

    Set `required_scope` on the view. Example:
        class ExternalLeadsView(APIView):
            required_scope = 'leads:read'

    Cross-org violations are logged as high-severity security events.
    """

    def has_permission(self, request, view) -> bool:
        from apps.organizations.models import DeveloperApiKey
        api_key = request.auth
        if not isinstance(api_key, DeveloperApiKey):
            return False

        required = getattr(view, 'required_scope', None)
        if required and required not in api_key.scopes:
            security_logger.warning(
                'API_KEY_SCOPE_DENIED: key_id=%s org=%s required=%s granted=%s path=%s',
                api_key.pk, api_key.organization_id, required, api_key.scopes, request.path,
            )
            return False
        return True

    def has_object_permission(self, request, view, obj) -> bool:
        from apps.organizations.models import DeveloperApiKey
        api_key = request.auth
        if not isinstance(api_key, DeveloperApiKey):
            return False

        obj_org = getattr(obj, 'organization', None) or getattr(obj, 'org', None)
        if obj_org is None:
            return True  # object carries no org FK — trust view-level scoping

        obj_org_id = str(obj_org.pk if hasattr(obj_org, 'pk') else obj_org)
        key_org_id = str(api_key.organization_id)

        if obj_org_id != key_org_id:
            security_logger.warning(
                'CROSS_ORG_ACCESS_ATTEMPT: key_id=%s auth_org=%s target_org=%s '
                'obj_type=%s obj_pk=%s path=%s method=%s',
                api_key.pk,
                key_org_id,
                obj_org_id,
                type(obj).__name__,
                getattr(obj, 'pk', '?'),
                request.path,
                request.method,
            )
            return False
        return True


# ── Throttle ───────────────────────────────────────────────────────────────────

class ApiKeyThrottle(SimpleRateThrottle):
    scope = 'api_key'

    def get_cache_key(self, request, view):
        from apps.organizations.models import DeveloperApiKey
        if isinstance(request.auth, DeveloperApiKey):
            return f'throttle_api_key_{request.auth.pk}'
        return None


# ── Serializers ────────────────────────────────────────────────────────────────

class ApiKeyCreateSerializer(serializers.Serializer):
    name   = serializers.CharField(max_length=100)
    scopes = serializers.ListField(
        child=serializers.CharField(), min_length=1, max_length=10
    )
    expires_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate_scopes(self, value):
        from apps.organizations.models import DeveloperApiKey
        invalid = set(value) - DeveloperApiKey.VALID_SCOPES
        if invalid:
            raise serializers.ValidationError(
                f"Unknown scopes: {sorted(invalid)}. "
                f"Valid: {sorted(DeveloperApiKey.VALID_SCOPES)}"
            )
        return value


class ApiKeyListSerializer(serializers.Serializer):
    id           = serializers.UUIDField()
    name         = serializers.CharField()
    key_prefix   = serializers.SerializerMethodField()
    scopes       = serializers.ListField(child=serializers.CharField())
    is_active    = serializers.BooleanField()
    created_at   = serializers.DateTimeField()
    last_used_at = serializers.DateTimeField(allow_null=True)
    expires_at   = serializers.DateTimeField(allow_null=True)

    def get_key_prefix(self, obj) -> str:
        return f"rtk_{obj.key_prefix}_{'*' * 20}"  # safe display format


# ── Key Management Views (JWT auth) ────────────────────────────────────────────

def _keys_org(user):
    """
    FBG-172: the organization whose API keys the caller manages — owner or org admin of the
    organization the request names (membership), or a legacy developer's own organization.
    Platform admins own no organization: they may only revoke. Others: 403 ``api_keys.forbidden``.
    """
    from apps.core.scope import ADMINS, org_role
    org, role = org_role(user)
    if org is None or role not in ADMINS:
        raise ApiError('Only organization owners and admins can manage API keys.', 'api_keys.forbidden', 403)
    return org


class DeveloperApiKeyListCreateView(APIView):
    """
    GET  /api/v1/external/keys/   — list this org's API keys
    POST /api/v1/external/keys/   — create a new API key (raw token returned once)
    """
    permission_classes = [IsAuthenticated]

    @API.keys_list
    def get(self, request):
        org = _keys_org(request.user)
        from apps.organizations.models import DeveloperApiKey
        keys = DeveloperApiKey.objects.filter(organization=org).order_by('-created_at')
        return Response(ApiKeyListSerializer(keys, many=True).data)

    @API.keys_create
    def post(self, request):
        org = _keys_org(request.user)

        ser = ApiKeyCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        from apps.organizations.api_keys import ApiKeyManager
        raw_token, instance = ApiKeyManager.generate(
            organization=org,
            name=ser.validated_data['name'],
            scopes=ser.validated_data['scopes'],
            expires_at=ser.validated_data.get('expires_at'),
        )

        return Response({
            'id':        str(instance.pk),
            'name':      instance.name,
            'token':     raw_token,       # shown exactly once
            'key_hint':  f"rtk_{instance.key_prefix}_{'*' * 20}",
            'scopes':    instance.scopes,
            'expires_at': instance.expires_at,
            'warning':   'Store this token securely. It will not be shown again.',
        }, status=status.HTTP_201_CREATED)


class DeveloperApiKeyRevokeView(APIView):
    """
    DELETE /api/v1/external/keys/<key_id>/ — soft-revoke an API key
    """
    permission_classes = [IsAuthenticated]

    @API.key_revoke
    def delete(self, request, key_id):
        from apps.organizations.models import DeveloperApiKey
        qs = DeveloperApiKey.objects.filter(pk=key_id, is_active=True)
        if getattr(request.user, 'role', None) != 'admin':
            qs = qs.filter(organization=_keys_org(request.user))

        key = qs.first()
        if not key:
            raise ApiError('Not found.', 'api_keys.not_found', 404)

        key.is_active = False
        key.save(update_fields=['is_active'])

        security_logger.info(
            'API_KEY_REVOKED: key_id=%s org=%s revoked_by=%s',
            key.pk, key.organization_id, request.user.pk,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


# ── External Data Views (API key auth) ─────────────────────────────────────────

class ExternalLeadsView(APIView):
    """
    GET  /api/v1/external/leads/       — list org's qualified leads
    """
    authentication_classes = [ApiKeyAuthentication]
    permission_classes     = [HasApiKeyScope]
    throttle_classes       = [ApiKeyThrottle]
    required_scope         = 'leads:read'

    @API.external_leads
    def get(self, request):
        from apps.leads.models import Lead
        from apps.leads.serializers import LeadSerializer

        api_key = request.auth
        leads = Lead.objects.filter(
            organization=api_key.organization
        ).select_related('agent').order_by('-created_at')[:100]

        return Response(LeadSerializer(leads, many=True).data)


class ExternalLeadDetailView(APIView):
    """
    GET /api/v1/external/leads/<lead_id>/ — retrieve one lead (cross-org isolation enforced)
    """
    authentication_classes = [ApiKeyAuthentication]
    permission_classes     = [HasApiKeyScope]
    throttle_classes       = [ApiKeyThrottle]
    required_scope         = 'leads:read'

    @API.external_lead
    def get(self, request, lead_id):
        from apps.leads.models import Lead
        from apps.leads.serializers import LeadSerializer

        try:
            lead = Lead.objects.select_related('organization').get(pk=lead_id)
        except Lead.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, lead)
        return Response(LeadSerializer(lead).data)


class ExternalInventoryView(APIView):
    """
    GET  /api/v1/external/inventory/   — list org's property inventory
    POST /api/v1/external/inventory/   — push a new listing into the org's inventory
    """
    authentication_classes = [ApiKeyAuthentication]
    permission_classes     = [HasApiKeyScope]
    throttle_classes       = [ApiKeyThrottle]

    def get_required_scope(self):
        return 'inventory:write' if self.request.method == 'POST' else 'inventory:read'

    @property
    def required_scope(self):
        return self.get_required_scope()

    @API.external_inventory
    def get(self, request):
        from apps.properties.models import Property
        from apps.properties.serializers import PropertyListSerializer

        api_key = request.auth
        props = Property.objects.filter(
            organization=api_key.organization, is_active=True
        ).order_by('-created_at')[:200]

        return Response(PropertyListSerializer(props, many=True, context={'request': request}).data)

    @API.external_inventory_add
    def post(self, request):
        from apps.properties.serializers import PropertyCreateSerializer

        api_key = request.auth
        ser = PropertyCreateSerializer(
            data=request.data,
            context={'request': request, 'organization': api_key.organization},
        )
        ser.is_valid(raise_exception=True)
        # QA-BE-031: the listing API's create path (trial-plan cap, review markets, publication and expiry
        # stamps, audit, location link, scoring). Was a bare save: a trial organization passed its 10-listing
        # cap, a listing went live unreviewed in a market that reviews listings, and published listings got
        # no expiry date.
        from django.db import IntegrityError, transaction
        from apps.properties.models import Property
        from .models import Organization
        from apps.properties.views import _check_trial_limit, save_new_listing
        org = api_key.organization
        user = request.user if getattr(request.user, 'pk', None) else None
        try:
            with transaction.atomic():
                Organization.objects.select_for_update().filter(pk=org.pk).first()    # cap: one push at a time
                _check_trial_limit(org)
                extra = {'organization': org, 'listing_owner_type': Property.ListingOwnerType.ORGANIZATION}
                if user is not None:
                    extra['owner'] = user
                prop = save_new_listing(ser, user, extra)
        except IntegrityError:
            raise ApiError('This listing could not be saved.', 'listing.ownership_invalid', 400)
        return Response({'id': str(prop.pk)}, status=status.HTTP_201_CREATED)
