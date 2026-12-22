import logging

from django.db.models import Avg, Count, Q, prefetch_related_objects
from django.utils import timezone
from django.db.models.functions import TruncMonth, TruncWeek

from apps.compliance.parsers import MaskedMultiPartParser
from apps.markets.services import user_timezone
from rest_framework import filters, status, viewsets
from rest_framework.views import APIView
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view, inline_serializer
from rest_framework import serializers as drf_serializers

from apps.core.errors import ApiError
from apps.core.permissions import IsOwnerOrReadOnly, IsAgentOrAdmin, get_admin_org, get_user_org
from apps.core.query_params import choice_param, int_param
from apps.core.throttles import PropertySearchThrottle, ScorePropertyThrottle
from . import openapi as API
from .models import Amenity, Property, PropertyImage
from .taxonomy import property_type_expression
from .serializers import (AmenitySerializer, BulkTransitionSerializer, ListingTransitionSerializer, PriceHistorySerializer,
                          PropertyCreateSerializer, PropertyDetailSerializer,
                          PropertyImageSerializer, PropertyListSerializer,
                          TransitionRequestSerializer)


logger = logging.getLogger(__name__)


def _transition_api_error(exc):
    """lifecycle.TransitionError → DRF exception (400 fields / 403 / 409)."""
    from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
    if exc.http_status == 400:
        return ValidationError(exc.fields or {'status': str(exc)})
    if exc.http_status == 403:
        return PermissionDenied(str(exc))
    err = APIException(str(exc))
    err.status_code = 409
    return err


def _manage_q(user):
    """Listings ``user`` manages (owner, listing agent, org owner/admin; ``lifecycle.can_manage``): any status."""
    if not getattr(user, 'is_authenticated', False):
        return Q(pk__in=[])
    from .lifecycle import org_admin_q
    return Q(owner=user) | Q(listed_by_agent__user=user) | org_admin_q(user)


def status_param(params) -> list[str] | None:
    raw = params.get('status', '').strip()
    if not raw:
        return None
    vals = [v.strip() for v in raw.split(',') if v.strip()]
    bad = [v for v in vals if v not in Property.Status.values]
    if bad or not vals:
        from rest_framework.exceptions import ValidationError
        raise ValidationError({'status': f"Unknown status: {', '.join(bad) or raw}."})
    return vals




def _admin_ownership(request, serializer) -> dict:
    """
    FBG-048: platform staff create a listing for an organization (``organization``), as a
    platform listing (``listing_owner_type=platform``) or for a client (``owner``).
    """
    import uuid as _uuid
    from rest_framework.exceptions import ValidationError
    from apps.organizations.models import Organization
    data = request.data if hasattr(request.data, 'get') else {}
    raw_org, kind = data.get('organization'), (data.get('listing_owner_type') or '').strip()
    if raw_org:
        try:
            org = Organization.objects.filter(pk=_uuid.UUID(str(raw_org))).first()
        except ValueError:
            org = None
        if org is None:
            raise ValidationError({'organization': 'Unknown organization.'})
        return {'organization': org, 'listing_owner_type': Property.ListingOwnerType.ORGANIZATION}
    if kind == Property.ListingOwnerType.PLATFORM:
        return {'listing_owner_type': Property.ListingOwnerType.PLATFORM}
    if serializer.validated_data.get('owner') is not None:
        return {'listing_owner_type': Property.ListingOwnerType.CLIENT}
    if kind and kind not in Property.ListingOwnerType.values:
        raise ValidationError({'listing_owner_type': f"One of: {', '.join(Property.ListingOwnerType.values)}."})
    raise ValidationError({'organization': 'Name the organization, send listing_owner_type=platform, or an owner.'})


_LIST_PARAMETERS = [
    OpenApiParameter('search', str, description=(
        'Full-text: every word must match, as a prefix (ADR-015). A full reference '
        'number (RT-LHR-2026-000000001) matches exactly.')),
    OpenApiParameter('ref_no', str, description='Exact reference number (case-insensitive).'),
    OpenApiParameter('status', str, description=(
        'Lifecycle status(es), comma-separated (T-1080). Default: public listings only '
        '(published, under_offer). Non-public statuses return only listings you manage.')),
    OpenApiParameter('city', str, description='City name, case-insensitive exact match.'),
    OpenApiParameter('type', str, enum=Property.PropertyType.values,
                     description='Deprecated (T-1070d): use category.'),
    OpenApiParameter('category', str, enum=Property.Category.values),
    OpenApiParameter('subtype', str, enum=[c[0] for c in Property.SUBTYPE_CHOICES]),
    OpenApiParameter('amenities', str, description=(
        'Comma-separated amenity keys; a listing must have all of them '
        '(at most 10).')),
    OpenApiParameter('location_id', int, description=(
        'Location id; matches it and every location under it (T-1060a).')),
    OpenApiParameter('legal_status', str, enum=Property.LegalStatus.values),
    OpenApiParameter('purpose', str, enum=Property.Purpose.values),
    OpenApiParameter('min_bedrooms', int, description='Inclusive (0-50).'),
    OpenApiParameter('min_bathrooms', int, description='Inclusive (0-50).'),
    OpenApiParameter('min_price', int, description='Inclusive, in the listing currency.'),
    OpenApiParameter('max_price', int, description='Inclusive, in the listing currency.'),
    OpenApiParameter('min_score', int, description='Minimum AI score (0-100).'),
    OpenApiParameter('near', str, description=(
        '"lat,lng": with radius_km, listings whose public point is within the radius '
        '(T-1060b). Adds distance_km; ordering=distance_km sorts by it.')),
    OpenApiParameter('radius_km', float, description='With near; default 5, max GEO_MAX_RADIUS_KM.'),
    OpenApiParameter('bbox', str, description='"min_lng,min_lat,max_lng,max_lat" (public point).'),
]


def _floats(params, name, n):
    from rest_framework.exceptions import ValidationError
    raw = params.get(name, '')
    try:
        values = [float(x) for x in raw.split(',')]
    except ValueError:
        values = []
    if len(values) != n:
        raise ValidationError({name: f'Expected {n} comma-separated numbers.'})
    return values


def apply_geo_filters(qs, params):
    """?near/radius_km and ?bbox (T-1060b); public point only (apps.geo.search)."""
    from django.conf import settings
    from rest_framework.exceptions import ValidationError
    from apps.geo.search import within_bbox, within_radius
    near = 'near' in params
    if near:
        lat, lng = _floats(params, 'near', 2)
        try:
            radius = float(params.get('radius_km') or 5)
        except ValueError:
            raise ValidationError({'radius_km': 'Must be a number.'})
        if not (0 < radius <= settings.GEO_MAX_RADIUS_KM):
            raise ValidationError({'radius_km': f'Must be in (0, {settings.GEO_MAX_RADIUS_KM:g}].'})
        try:
            qs = within_radius(qs, lat, lng, radius)
        except ValueError as exc:
            raise ValidationError({'near': str(exc)})
    elif 'distance_km' in (params.get('ordering') or ''):
        raise ValidationError({'ordering': 'distance_km needs near=lat,lng.'})
    if 'bbox' in params:
        min_lng, min_lat, max_lng, max_lat = _floats(params, 'bbox', 4)
        try:
            qs = within_bbox(qs, min_lng, min_lat, max_lng, max_lat)
        except ValueError as exc:
            raise ValidationError({'bbox': str(exc)})
    return qs


def _check_trial_limit(org):
    """TRIAL plan gate: at most 10 listings per organization. Inside the transaction that creates the listing."""
    from apps.organizations.models import Organization
    if org and org.plan == Organization.Plan.TRIAL:
        # QA-BE-053: one at a time, or listings created at the same moment all pass at nine.
        Organization.objects.select_for_update(no_key=True).filter(pk=org.pk).first()
    if org and org.plan == Organization.Plan.TRIAL and Property.objects.filter(organization=org).count() >= 10:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("Trial plan limit reached (10 properties). Upgrade to add more listings.")


def save_new_listing(serializer, user, extra: dict):
    """Insert a validated new listing with its lifecycle (status rules, publication stamps and audit,
    location link, scoring). The listing API and the API-key inventory push both come here (QA-BE-031)."""
    from .lifecycle import TransitionError, initial_status, on_create
    _P = Property
    try:
        from apps.markets.services import default_country, market_code_for_country
        names = {f.name for f in _P._meta.concrete_fields} | {f.attname for f in _P._meta.concrete_fields}
        like = _P(**{k: v for k, v in {**serializer.validated_data, **extra}.items() if k in names},
                  **({} if serializer.validated_data.get('market') else {'market_id': market_code_for_country(
                      serializer.validated_data.get('country') or default_country())}))
        like._normalise_size_and_taxonomy()
        extra['status'] = initial_status(serializer.validated_data.pop('status', None), like, user)
    except TransitionError as exc:
        raise _transition_api_error(exc)
    from .price_history import price_change_context
    with price_change_context(user=user, source='api'):
        prop = serializer.save(**extra)
    on_create(prop, user)
    if 'location_ref' not in serializer.validated_data:
        from apps.locations.matching import link_listing
        link_listing(prop)
    try:
        from apps.properties.tasks import score_property_task
        score_property_task.delay(str(prop.id))
    except ImportError:
        pass
    return prop


class CanManageListing(BasePermission):
    """Object rule for listing edits: ``lifecycle.can_manage`` (KI-055)."""
    message = 'Only the owner or the listing agent can edit this listing.'

    def has_object_permission(self, request, view, obj):
        from .lifecycle import can_manage
        return can_manage(request.user, obj)


class CanCreateListing(BasePermission):
    """
    KI-166: the membership role in the active organization decides, not the account type: every member
    but a viewer may list (matrix ``listings.manage_own``). Clients without an organization list on WhatsApp.
    """
    message = 'Your role does not allow adding listings.'

    def has_permission(self, request, view):
        from apps.core.scope import AGENTS, STAFF, membership_context
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if user.role == 'admin':                # QA-BE-023: listing staff only (FBG-109), was any admin
            from apps.properties.lifecycle import is_staff
            return is_staff(user)
        _, role, _ = membership_context(user)
        if role is None:                        # no organization: perform_create tells agents and developers so
            return user.role in ('agent', 'developer')
        return role in STAFF + AGENTS


@extend_schema_view(list=extend_schema(parameters=_LIST_PARAMETERS))
class PropertyViewSet(viewsets.ModelViewSet):
    # Visibility by status is applied in get_queryset (T-1080).
    queryset = Property.objects.all()
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [filters.OrderingFilter]
    throttle_classes = [PropertySearchThrottle]

    def get_permissions(self):
        if self.action == 'create':
            return [CanCreateListing()]
        if self.action in ('update', 'partial_update'):
            # KI-055 (owner decision 2026-11-30): editing follows lifecycle.can_manage (owner, listing
            # agent, staff), like status changes and photos. Deleting keeps the owner/admin rule.
            return [IsAuthenticated(), CanManageListing()]
        return super().get_permissions()
    ordering_fields = ['ai_score', 'price', 'created_at', 'distance_km']
    ordering        = ['-created_at']

    def get_serializer_class(self):
        if self.action == 'list':    return PropertyListSerializer
        if self.action == 'create':  return PropertyCreateSerializer
        return PropertyDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset().select_related(
            'owner', 'organization', 'assigned_agent', 'listed_by_agent', 'location_ref'
        ).prefetch_related('images', 'amenities')
        user = self.request.user

        # Lifecycle visibility (T-1080): the public sees published / under offer;
        # owners and listing agents also see their own listings in any status.
        from .lifecycle import is_staff
        statuses = status_param(self.request.query_params)
        staff = is_staff(user)
        # FBG-049: with X-Organization-ID the route organization decides, for every member;
        # its staff (owner … CRM operator) read listings in any status, agents live + their own.
        from apps.core.scope import STAFF, membership_context, selector_given
        route_org = None
        if user.is_authenticated and user.role != 'admin' and selector_given():
            route_org, route_role, _ = membership_context(user)
            qs = qs.filter(organization=route_org) if route_org is not None else qs.none()
            staff = staff or (route_org is not None and route_role in STAFF)
        if statuses:
            qs = qs.filter(status__in=statuses)
            if not staff and set(statuses) - Property.VISIBLE_STATUSES:
                qs = qs.filter(Q(is_active=True) | _manage_q(user))
        elif self.action == 'list':
            qs = qs.filter(is_active=True)
        elif self.action == 'mine':
            qs = qs.exclude(status=Property.Status.ARCHIVED)
            if not staff:
                qs = qs.filter(Q(is_active=True) | _manage_q(user))
        elif not staff:
            qs = qs.filter(Q(is_active=True) | _manage_q(user))

        # Without the header: developers see only their org's inventory
        if user.is_authenticated and user.role != 'admin' and selector_given():
            pass                                        # scoped to the route organization above
        elif user.is_authenticated and user.role == 'developer':
            org = get_user_org(user)
            # Empty, but keep going: later steps add annotations (distance_km)
            # that ?ordering= may name.
            qs = qs.filter(organization=org) if org else qs.none()

        # Agents see only their org's inventory (freelance agents see all active)
        elif user.is_authenticated and user.role == 'agent':
            org = get_user_org(user)
            qs = qs.filter(organization=org) if org else qs.none()

        # Consumers never see other orgs' sandbox / demo inventory (ADR-002).
        # A client's own private listings stay visible to them.
        elif user.is_authenticated and user.role not in ('admin', 'developer', 'agent'):
            qs = qs.filter(Q(pk__in=Property.objects.visible_to(None).values('pk')) | _manage_q(user))

        params = self.request.query_params
        if (ref_no := params.get('ref_no', '').strip()):
            # Generated refs are upper-case: exact match uses the unique index (KI-036).
            qs = qs.filter(ref_no=ref_no.upper())
        if (city := params.get('city')):
            qs = qs.filter(city__iexact=city)
        if (ptype := choice_param(params, 'type', Property.PropertyType.values)):
            from .taxonomy import categories_for_property_type
            qs = qs.filter(category__in=categories_for_property_type(ptype))   # legacy alias
        if (category := choice_param(params, 'category', Property.Category.values)):
            qs = qs.filter(category=category)
        if (subtype := choice_param(params, 'subtype', [c[0] for c in Property.SUBTYPE_CHOICES])):
            qs = qs.filter(subtype=subtype)
        if (loc_id := int_param(params, 'location_id', min_value=1, clamp=False)) is not None:
            from apps.locations.models import Location
            loc = Location.objects.filter(pk=loc_id).only('path').first()
            if loc is None:
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'location_id': 'Unknown location.'})
            qs = qs.filter(loc.descendants_q('location_ref__path'))
        qs = apply_geo_filters(qs, params)
        if (keys := amenity_keys_param(params)):
            from .taxonomy import filter_all_amenities
            qs = filter_all_amenities(qs, keys)
        if (legal := choice_param(params, 'legal_status', Property.LegalStatus.values)):
            qs = qs.filter(legal_status=legal)
        if (purpose := choice_param(params, 'purpose', Property.Purpose.values)):
            qs = qs.filter(purpose=purpose)
        if (beds := int_param(params, 'min_bedrooms', max_value=50, clamp=False)) is not None:
            qs = qs.filter(bedrooms__gte=beds)
        if (baths := int_param(params, 'min_bathrooms', max_value=50, clamp=False)) is not None:
            qs = qs.filter(bathrooms__gte=baths)
        min_price = int_param(params, 'min_price')
        max_price = int_param(params, 'max_price')
        if min_price is not None and max_price is not None and min_price > max_price:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'min_price': 'Must not exceed max_price.'})
        if min_price is not None:
            qs = qs.filter(price__gte=min_price)
        if max_price is not None:
            qs = qs.filter(price__lte=max_price)
        if (min_score := int_param(params, 'min_score', max_value=100, clamp=False)) is not None:
            qs = qs.filter(ai_score__gte=min_score)
        if (expires_before := params.get('expires_before', '').strip()):           # FBG-036
            from apps.core.dates import parse_date, parse_datetime
            from rest_framework.exceptions import ValidationError
            when = parse_datetime(expires_before)
            if when is None and (day := parse_date(expires_before)) is not None:
                from datetime import datetime, time
                when = datetime.combine(day, time.min)
            if when is None:
                raise ValidationError({'expires_before': 'Use an ISO 8601 date or date-time.'})
            if timezone.is_naive(when):
                when = timezone.make_aware(when)
            qs = qs.filter(expires_at__isnull=False, expires_at__lt=when)
        if (agent_id := int_param(params, 'agent', min_value=1, clamp=False)) is not None:        # FBG-050
            qs = qs.filter(Q(listed_by_agent_id=agent_id) | Q(assigned_agent_id=agent_id))
        if search_term := params.get('search', '').strip():
            # Index-backed (prop_search_tsv_gin); see ADR-015 and T-1070f.
            from .text_search import apply_text_search
            qs = apply_text_search(qs, search_term)
        return qs

    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        listing = getattr(self, '_retrieved', None)          # set by get_object below
        if listing is not None and listing.status in Property.VISIBLE_STATUSES and listing.is_active:
            from .analytics import detail_viewed
            detail_viewed(request, listing)       # T-3060; the lister's own side is not counted
        return response

    def get_object(self):
        obj = super().get_object()
        if self.action == 'retrieve':
            self._retrieved = obj
        return obj

    @extend_schema(responses={201: PropertyDetailSerializer})
    def create(self, request, *args, **kwargs):
        """FBG-052: 201 with the detail representation (id, ref_no, status …) of the new listing."""
        from django.db import IntegrityError
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            from django.db import transaction
            with transaction.atomic():
                self.perform_create(serializer)
        except IntegrityError as exc:
            logger.warning('listing create refused by a constraint: %s', exc)
            raise ApiError('This listing needs an owner: name the organization (or a platform listing).',
                           'listing.ownership_invalid', 400)
        out = PropertyDetailSerializer(serializer.instance, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        from .models import Property as _P
        user = self.request.user

        if user.role == 'admin':
            extra = _admin_ownership(self.request, serializer)        # FBG-048 (was: none → 500)
        else:
            # KI-166: the organization the caller acts for, whatever the account type (CanCreateListing).
            from rest_framework.exceptions import PermissionDenied
            org = get_user_org(user)
            if not org:
                raise PermissionDenied("No organization found.")
            _check_trial_limit(org)
            extra = {'organization': org, 'listing_owner_type': _P.ListingOwnerType.ORGANIZATION}
            agent_profile = getattr(user, 'agent_profile', None) if user.role == 'agent' else None
            # Whoever creates a listing can finish it (lifecycle.can_manage): as its agent, else as its owner.
            extra.update({'listed_by_agent': agent_profile} if agent_profile else {'owner': user})
        save_new_listing(serializer, user, extra)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated])
    def request_verification(self, request, pk=None):
        prop = self.get_object()
        is_owner = (prop.owner == request.user)
        is_org_admin = (
            request.user.role == 'developer'
            and prop.organization is not None
            and get_admin_org(request.user) == prop.organization       # QA-BE-027: owner/org admin, was any member
        )
        is_agent_of_prop = (
            request.user.role == 'agent'
            and prop.listed_by_agent is not None
            and getattr(request.user, 'agent_profile', None) == prop.listed_by_agent
        )
        from apps.core.permissions import is_platform_role                  # QA-BE-026: verification desk, was any admin
        desk = is_platform_role(request.user, 'ops_admin', 'compliance_admin')
        if not is_owner and not is_org_admin and not is_agent_of_prop and not desk:
            return Response(
                {'detail': 'Not authorized to request verification for this property.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        # FBG-053: one open request per listing; asking again returns it (200). The listing shows
        # legal_status=pending until a moderator decides.
        from django.db import transaction
        from apps.verification.models import Verification
        with transaction.atomic():
            Property.objects.select_for_update().filter(pk=prop.pk).first()
            open_request = (Verification.objects.filter(property=prop, status=Verification.Status.PENDING)
                            .order_by('created_at').first())
            created = open_request is None
            if created:
                open_request = Verification.objects.create(
                    property=prop, requested_by=request.user, status=Verification.Status.PENDING)
                if prop.legal_status == Property.LegalStatus.UNVERIFIED:
                    Property.objects.filter(pk=prop.pk).update(legal_status=Property.LegalStatus.PENDING)
        return Response(
            {'verification_id': str(open_request.id), 'status': open_request.status, 'created': created,
             'requested_at': open_request.created_at.isoformat()},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='verifications')
    def verifications(self, request, pk=None):
        """FBG-053: the listing's verification requests, newest first (people who manage it only)."""
        from .lifecycle import can_manage
        from apps.verification.models import Verification
        prop = self.get_object()
        if not can_manage(request.user, prop):
            raise ApiError('You cannot manage this listing.', 'listing.not_manager', 403)
        rows = Verification.objects.filter(property=prop).order_by('-created_at')[:50]
        return Response([{
            'id': str(v.id), 'status': v.status, 'requested_at': v.created_at.isoformat(),
            'reviewed_at': _iso(v.verified_at),
            'reason': v.notes if v.status != Verification.Status.PENDING else '',
        } for v in rows])

    @extend_schema(request=None, responses={200: inline_serializer('RescoreQueued', {                 # FBG-109
        'queued': drf_serializers.BooleanField(), 'property_id': drf_serializers.CharField()})})
    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated],
            url_path='rescore', throttle_classes=[ScorePropertyThrottle])
    def rescore(self, request, pk=None):
        from .lifecycle import is_staff
        if not is_staff(request.user):                                                  # FBG-109: super/ops
            raise ApiError('Admin only.', 'listing.admin_only', 403)
        prop = self.get_object()
        from apps.properties.tasks import score_property_task
        score_property_task.delay(str(prop.id))
        return Response({'queued': True, 'property_id': str(prop.id)})

    @extend_schema(request=None, responses={200: inline_serializer('RescoreAllQueued', {
        'queued': drf_serializers.BooleanField()})})
    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated],
            url_path='rescore-all', throttle_classes=[ScorePropertyThrottle])
    def rescore_all(self, request):
        from .lifecycle import is_staff
        if not is_staff(request.user):                                                  # FBG-109: super/ops
            raise ApiError('Admin only.', 'listing.admin_only', 403)
        from apps.properties.tasks import rescore_all_properties_task
        rescore_all_properties_task.delay()
        return Response({'queued': True})

    @action(detail=False, methods=['get'])
    def mine(self, request):
        from django.db.models import Q as _Q
        user = request.user
        base = self.get_queryset()
        if user.role == 'agent':
            try:
                profile = user.agent_profile
                qs = base.filter(
                    _Q(owner=user) | _Q(listed_by_agent=profile)
                )
            except Exception:
                qs = base.filter(owner=user)
        else:
            qs = base.filter(owner=user)
        serializer = PropertyListSerializer(qs, many=True, context={'request': request})
        return Response(serializer.data)

    @extend_schema(request={'multipart/form-data': inline_serializer('ImageUpload', {
                       'images': drf_serializers.ListField(child=drf_serializers.ImageField()),
                       'alt_text': drf_serializers.CharField(required=False)})},
                   responses=PropertyImageSerializer(many=True))
    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated],
            url_path='upload-images', parser_classes=[MaskedMultiPartParser])
    def upload_images(self, request, pk=None):
        """
        Upload up to MAX_IMAGES_PER_LISTING images (T-1110). Each file is
        sniffed, decoded under a pixel budget and re-encoded (metadata
        stripped) before storage; one bad file rejects the whole request.
        """
        from django.conf import settings
        from django.db import transaction
        from apps.core.images import ImageRejected, sanitize_image
        from .lifecycle import can_manage
        prop = self.get_object()
        if not can_manage(request.user, prop):
            return Response({'detail': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
        files = request.FILES.getlist('images')
        if not files:
            return Response({'detail': 'No images provided.'}, status=status.HTTP_400_BAD_REQUEST)
        limit = settings.MAX_IMAGES_PER_LISTING
        if len(files) > limit:
            return Response({'detail': f'Max {limit} images per listing.'}, status=status.HTTP_400_BAD_REQUEST)
        cleaned, errors = [], {}
        for i, f in enumerate(files):
            try:
                cleaned.append(sanitize_image(f, thumbnail_side=settings.IMAGE_THUMB_SIDE))
            except ImageRejected as exc:
                errors[f'images[{i}]'] = str(exc)             # never echo the client file name
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        if len({c.sha256 for c in cleaned}) != len(cleaned):
            return Response({'detail': 'The same image was sent twice.'}, status=status.HTTP_400_BAD_REQUEST)
        alt = (request.data.get('alt_text') or '')[:250]
        with transaction.atomic():
            Property.objects.select_for_update().filter(pk=prop.pk).first()     # serialise uploads
            existing = list(prop.images.values_list('sha256', flat=True))
            if len(existing) + len(cleaned) > limit:
                return Response({'detail': f'Max {limit} images per listing. {len(existing)} already uploaded.'},
                                status=status.HTTP_400_BAD_REQUEST)
            if set(existing) & {c.sha256 for c in cleaned}:
                return Response({'detail': 'This image is already on the listing.'},
                                status=status.HTTP_400_BAD_REQUEST)
            created = [PropertyImage.objects.create(
                property=prop, image=c.content, thumbnail=c.thumbnail, order=len(existing) + i,
                alt_text=alt, width=c.width, height=c.height, size_bytes=c.size, sha256=c.sha256, dhash=c.dhash,
                uploaded_by=request.user) for i, c in enumerate(cleaned)]
        serializer = PropertyImageSerializer(created, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(methods=['PATCH'], request=PropertyImageSerializer, responses=PropertyImageSerializer)
    @extend_schema(methods=['DELETE'], responses={204: None})
    @action(detail=True, methods=['patch', 'delete'], permission_classes=[IsAuthenticated],
            url_path=r'images/(?P<image_id>[0-9a-f-]+)')
    def delete_image(self, request, pk=None, image_id=None):
        """PATCH caption / alt_text; DELETE removes the image and its thumbnail."""
        from .lifecycle import can_manage
        prop = self.get_object()
        if not can_manage(request.user, prop):
            return Response({'detail': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
        try:
            img = prop.images.get(id=image_id)
        except (PropertyImage.DoesNotExist, ValueError):
            return Response({'detail': 'Image not found.'}, status=status.HTTP_404_NOT_FOUND)
        if request.method == 'PATCH':
            ser = PropertyImageSerializer(img, data=request.data, partial=True, context={'request': request})
            ser.is_valid(raise_exception=True)
            ser.save()
            return Response(ser.data)
        if img.thumbnail:
            img.thumbnail.delete(save=False)
        img.image.delete(save=False)
        img.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=inline_serializer('ImageOrder', {
                       'ids': drf_serializers.ListField(child=drf_serializers.UUIDField())}),
                   responses=PropertyImageSerializer(many=True))
    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated],
            url_path='images/reorder')
    def reorder_images(self, request, pk=None):
        """POST {ids: [...]}: the listing's image ids in the new order (all of them)."""
        from .lifecycle import can_manage
        prop = self.get_object()
        if not can_manage(request.user, prop):
            return Response({'detail': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
        ids = [str(i) for i in (request.data.get('ids') or [])]
        current = {str(i) for i in prop.images.values_list('id', flat=True)}
        if len(ids) != len(set(ids)) or set(ids) != current:
            return Response({'ids': 'Give every image id of this listing exactly once.'},
                            status=status.HTTP_400_BAD_REQUEST)
        for order, image_id in enumerate(ids):
            PropertyImage.objects.filter(pk=image_id, property=prop).update(order=order)
        fresh = PropertyImage.objects.filter(property=prop).order_by('order', 'created_at')
        return Response(PropertyImageSerializer(fresh, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'], url_path='recommended')
    def recommended(self, request):
        """GET /properties/recommended/?lead=<uuid> — top matching properties for a lead."""
        lead_id = request.query_params.get('lead')
        if not lead_id:
            return Response({'detail': 'lead param required.'}, status=status.HTTP_400_BAD_REQUEST)

        from apps.leads.models import Lead
        from django.shortcuts import get_object_or_404
        from apps.properties.recommendations import recommend_for_lead

        if not (request.user.is_staff or request.user.role in ('admin', 'developer', 'agent')):
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        from apps.core.scope import LEAD_ADMINS, admin_may_call
        if not admin_may_call(request, LEAD_ADMINS):                                   # KI-159
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        lead = get_object_or_404(Lead, id=lead_id)

        # Org scoping: developers and agents can only access their own org's leads
        user = request.user
        if user.role in ('developer', 'agent'):
            org = get_user_org(user)
            if not org:
                return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
            if lead.organization_id and str(lead.organization_id) != str(org.id):
                return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        props = recommend_for_lead(lead)
        prefetch_related_objects(props, 'amenities')
        return Response(PropertyListSerializer(props, many=True, context={'request': request}).data)

    def perform_update(self, serializer):
        from .price_history import price_change_context
        from django.db import transaction
        from .lifecycle import TransitionError, transition
        before = (serializer.instance.city, serializer.instance.location, serializer.instance.market_id)
        want_active = serializer.validated_data.pop('is_active', None)
        with transaction.atomic(), price_change_context(user=self.request.user, source='api'):
            prop = serializer.save()
            if want_active is not None and want_active != prop.is_active:
                # Legacy toggle → audited transition (published / archived).
                to = Property.Status.PUBLISHED if want_active else Property.Status.ARCHIVED
                try:
                    transition(prop, to, actor=self.request.user, reason='is_active via API')
                except TransitionError as exc:
                    raise _transition_api_error(exc)
            from apps.moderation.services import after_edit
            after_edit(prop, self.request.user)
        if 'location_ref' not in serializer.validated_data and \
                (prop.city, prop.location, prop.market_id) != before:
            from apps.locations.matching import link_listing
            link_listing(prop, force=True)        # the text moved: re-match

    @extend_schema(methods=['GET'], responses=inline_serializer('ListingLifecycle', {
                       'status': drf_serializers.CharField(),
                       'allowed': drf_serializers.ListField(child=drf_serializers.CharField()),
                       'history': ListingTransitionSerializer(many=True),
                       'takedown': inline_serializer('ListingTakedown', {
                           'reason_code': drf_serializers.CharField(), 'note': drf_serializers.CharField(),
                           'appeal': drf_serializers.ChoiceField(choices=['none', 'pending', 'upheld'])},
                           allow_null=True)}))
    @extend_schema(methods=['POST'], request=TransitionRequestSerializer,
                   responses=PropertyDetailSerializer)
    # UX-J9: can_manage below decides (owner, listing agent, staff, org owner/admin), as for edits (KI-055) and
    # bulk-transition. The viewset default (IsOwnerOrReadOnly) refused every POST on an organization listing,
    # which has a listing agent or org admins but no owner: nobody there could publish a draft or mark it sold.
    @action(detail=True, methods=['get', 'post'], url_path='transitions', permission_classes=[IsAuthenticated])
    def transitions(self, request, pk=None):
        """
        GET: current status, the targets you may move to, and the audit trail
        (listers and staff only). POST {to, reason}: change status — 409 on an
        invalid edge, 403 if not yours / moderator-only, 400 if incomplete.
        """
        from .lifecycle import TransitionError, allowed_targets, can_manage, transition
        prop = self.get_object()
        if not can_manage(request.user, prop):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('You cannot manage this listing.')
        if request.method == 'GET':
            from apps.moderation.services import takedown
            return Response({'status': prop.status,
                             'allowed': allowed_targets(prop, request.user),
                             'history': ListingTransitionSerializer(
                                 prop.transitions.select_related('actor')[:100], many=True).data,
                             'takedown': takedown(prop)})
        body = TransitionRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            transition(prop, body.validated_data['to'], actor=request.user,
                       reason=body.validated_data['reason'])
        except TransitionError as exc:
            raise _transition_api_error(exc)
        return Response(PropertyDetailSerializer(prop, context=self.get_serializer_context()).data)

    @extend_schema(request=BulkTransitionSerializer, responses=inline_serializer('BulkTransitionResult', {
        'results': drf_serializers.ListField(child=drf_serializers.DictField()),
        'succeeded': drf_serializers.IntegerField(), 'failed': drf_serializers.IntegerField()}))
    @action(detail=False, methods=['post'], url_path='bulk-transition', permission_classes=[IsAuthenticated])
    def bulk_transition(self, request):
        """
        FBG-024: POST {ids, to, reason} — each listing goes through the lifecycle on its own:
        ``{id, ok, status}`` or ``{id, ok: false, code, detail}`` (not_found, forbidden, invalid, incomplete).
        """
        from .lifecycle import TransitionError, can_manage, transition
        body = BulkTransitionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        to, reason = body.validated_data['to'], body.validated_data['reason']
        ids = list(dict.fromkeys(body.validated_data['ids']))
        found = {p.pk: p for p in Property.objects.filter(pk__in=ids).select_related(
            'owner', 'organization', 'listed_by_agent', 'assigned_agent')}
        results = []
        for pk in ids:
            prop = found.get(pk)
            if prop is None or not can_manage(request.user, prop):
                results.append({'id': str(pk), 'ok': False, 'code': 'not_found',
                                'detail': 'Listing not found or not yours.'})
                continue
            try:
                transition(prop, to, actor=request.user, reason=reason)
                results.append({'id': str(pk), 'ok': True, 'status': to})
            except TransitionError as exc:
                code = {400: 'incomplete', 403: 'forbidden'}.get(exc.http_status, 'invalid')
                results.append({'id': str(pk), 'ok': False, 'code': code, 'detail': str(exc),
                                **({'fields': exc.fields} if getattr(exc, 'fields', None) else {})})
        ok = sum(1 for r in results if r['ok'])
        return Response({'results': results, 'succeeded': ok, 'failed': len(results) - ok})

    @extend_schema(responses=PriceHistorySerializer(many=True))
    @action(detail=True, methods=['get'], url_path='price-history')
    def price_history(self, request, pk=None):
        """GET /properties/{id}/price-history/ — newest first; same visibility as the listing."""
        prop = self.get_object()
        qs = prop.price_history.all()
        page = self.paginate_queryset(qs)
        if page is not None:
            return self.get_paginated_response(PriceHistorySerializer(page, many=True).data)
        return Response(PriceHistorySerializer(qs, many=True).data)

    @action(detail=True, methods=['get'], url_path='similar')
    def similar(self, request, pk=None):
        """GET /properties/{id}/similar/ — active listings similar to this property."""
        from apps.properties.recommendations import similar_to
        prop = self.get_object()
        props = similar_to(prop)
        prefetch_related_objects(props, 'amenities')
        return Response(PropertyListSerializer(props, many=True, context={'request': request}).data)


MAX_AMENITY_FILTERS = 10


def _iso(value):
    return value.isoformat() if value else None


def amenity_keys_param(params, name='amenities') -> list[str]:
    """Parse `?amenities=gym,pool`; unknown or inactive keys → 400."""
    from . import taxonomy
    keys = taxonomy.parse_amenity_keys(params.get(name, ''))
    if not keys:
        return []
    from rest_framework.exceptions import ValidationError
    if len(keys) > MAX_AMENITY_FILTERS:
        raise ValidationError({name: f'At most {MAX_AMENITY_FILTERS} keys.'})
    known = taxonomy.active_amenity_keys(keys)
    unknown = [k for k in keys if k not in known]
    if unknown:
        raise ValidationError({name: f"Unknown amenity: {', '.join(unknown)}."})
    return keys


class PropertyTaxonomyView(APIView):
    """
    GET /properties/taxonomy/?market=PK&lang=ur
    Listing categories with their subtypes, and the active amenities
    (limited to those available in ``market`` when given).
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[
            OpenApiParameter('market', str, description='Two-letter market code.'),
            OpenApiParameter('lang', str, description='Label language (falls back to en).'),
        ],
        responses=inline_serializer('ListingTaxonomy', {
            'categories': drf_serializers.ListField(child=inline_serializer('ListingCategory', {
                'key': drf_serializers.CharField(),
                'label': drf_serializers.CharField(),
                'subtypes': drf_serializers.ListField(child=inline_serializer('ListingSubtype', {
                    'key': drf_serializers.CharField(), 'label': drf_serializers.CharField()})),
            })),
            'amenities': AmenitySerializer(many=True),
        }),
    )
    def get(self, request):
        from . import taxonomy
        market = (request.query_params.get('market') or '').strip().upper() or None
        if market and (len(market) != 2 or not market.isalpha()):
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'market': 'Must be a two-letter market code.'})
        lang = (request.query_params.get('lang') or 'en').strip().lower()[:10]
        amenities = [a for a in Amenity.objects.filter(is_active=True) if a.available_in(market)]
        return Response({
            'categories': [
                {'key': c, 'label': taxonomy.CATEGORY_LABELS[c],
                 'subtypes': [{'key': s, 'label': taxonomy.subtype_label(s)}
                              for s in taxonomy.SUBTYPES[c]]}
                for c in taxonomy.CATEGORIES
            ],
            'amenities': AmenitySerializer(amenities, many=True, context={'lang': lang}).data,
        })


class PropertyCompareView(APIView):
    """
    GET /properties/compare/?ids=uuid1,uuid2,uuid3
    Returns full detail for up to 4 properties side-by-side.
    """
    permission_classes = [IsAgentOrAdmin]

    @API.compare
    def get(self, request):
        ids_raw = request.query_params.get('ids', '')
        ids = [i.strip() for i in ids_raw.split(',') if i.strip()]
        if not ids:
            raise ApiError("Provide 'ids' as comma-separated UUIDs.", 'compare.ids_required', 400)
        if len(ids) > 4:
            raise ApiError('Maximum 4 properties can be compared at once.', 'compare.too_many', 400)
        import uuid
        try:
            ids = [str(uuid.UUID(i)) for i in ids]
        except ValueError:
            raise ApiError("'ids' must be valid UUIDs.", 'compare.invalid_ids', 400)
        props = Property.objects.filter(id__in=ids, is_active=True)
        user = request.user
        if user.role == 'developer':
            org = get_user_org(user)
            if not org:
                props = Property.objects.none()
            else:
                props = props.filter(organization=org)
        elif user.role == 'agent':
            org = get_user_org(user)
            props = props.filter(organization=org) if org else props.filter(
                Q(pk__in=Property.objects.visible_to(None).values('pk')) | _manage_q(user))
        return Response({
            'count': props.count(),
            'results': PropertyDetailSerializer(props, many=True, context={'request': request}).data,
        })


class PropertyMarketTrendsView(APIView):
    """
    GET /properties/market-trends/?city=Lahore&period=monthly|weekly
    Returns average price and listing count per city per time period.
    """
    permission_classes = [IsAgentOrAdmin]

    @API.market_trends
    def get(self, request):
        city   = request.query_params.get('city', '').strip()
        period = request.query_params.get('period', 'monthly')

        qs = Property.objects.filter(is_active=True, price__isnull=False)
        user = request.user
        if user.role == 'developer':
            org = get_user_org(user)
            if not org:
                return Response({'results': []})
            qs = qs.filter(organization=org)
        elif user.role == 'agent':
            org = get_user_org(user)
            qs = qs.filter(organization=org) if org else qs.filter(
                Q(pk__in=Property.objects.visible_to(None).values('pk')) | _manage_q(user))
        if city:
            qs = qs.filter(city__icontains=city)
        if purpose := choice_param(request.query_params, 'purpose', Property.Purpose.values):   # FBG-132
            qs = qs.filter(purpose=purpose)

        trunc_fn = TruncMonth if period == 'monthly' else TruncWeek

        data = list(
            qs
            .annotate(period=trunc_fn('created_at', tzinfo=user_timezone(user)))
            .annotate(property_type=property_type_expression())
            # FBG-132: sale and rent asking prices, and prices in different currencies, are never averaged together
            .values('period', 'city', 'property_type', 'purpose', 'price_type', 'currency')
            .annotate(avg_price=Avg('price'), count=Count('id'))
            .order_by('city', 'period', 'purpose', 'currency')
        )

        # Serialize datetime fields to ISO strings
        for row in data:
            if row.get('period'):
                row['period'] = row['period'].date().isoformat()

        return Response({'results': data})