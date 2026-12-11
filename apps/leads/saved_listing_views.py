"""
A lead's kept listings (FBG-148), under ``/api/v1/leads/``:

    GET    <lead id>/listings/                       newest first, each with its public card (null when hidden)
    POST   <lead id>/listings/  {property, note?}    keep one (201; 200 when it was already kept)
    DELETE <lead id>/listings/<property id>/         stop keeping it (204)

Whoever may open the lead (``scoped_leads``: the organization's staff, the lead's agent) may keep
listings for it. A listing can be kept when consumers may see it, or when it is one of the lead's
organization's own listings (any status).
"""
from django.db import IntegrityError, transaction
from django.db.models import prefetch_related_objects
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Lead, LeadListing
from .views import IsDashboardUser


class KeepListingSerializer(serializers.Serializer):
    property = serializers.UUIDField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)


class KeptListingSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    property_id = serializers.UUIDField()
    note = serializers.CharField(allow_blank=True)
    added_by_name = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()
    listing = serializers.JSONField(allow_null=True, help_text='The public card (as search results); null when '
                                                               'the listing is no longer shown to consumers')
    status = serializers.CharField(help_text='The listing status now')


def _lead(request, pk) -> Lead:
    from .scope import scoped_leads
    lead = scoped_leads(request.user).filter(pk=pk).first()
    if lead is None:
        raise exceptions.NotFound('Lead not found.')
    return lead


def _row(kept: LeadListing, request, shown: set) -> dict:
    from apps.properties.public_listings import card
    p = kept.property
    return {'id': kept.pk, 'property_id': p.pk, 'note': kept.note,
            'added_by_name': getattr(kept.added_by, 'name', None) or None, 'created_at': kept.created_at,
            'listing': card(p, request) if p.pk in shown else None, 'status': p.status}


class LeadListingsView(APIView):
    permission_classes = [IsDashboardUser]

    @extend_schema(operation_id='leads_listings_list', responses={200: KeptListingSerializer(many=True)})
    def get(self, request, pk):
        from apps.properties.models import Property
        from apps.properties.public_listings import safe_images
        lead = _lead(request, pk)
        rows = list(LeadListing.objects.filter(lead=lead).select_related('property', 'added_by')[:200])
        listings = [r.property for r in rows]
        prefetch_related_objects(listings, safe_images())
        shown = set(Property.objects.visible_to(lead.organization_id)
                    .filter(pk__in=[p.pk for p in listings]).values_list('pk', flat=True))
        return Response(KeptListingSerializer([_row(r, request, shown) for r in rows], many=True).data)

    @extend_schema(operation_id='leads_listings_keep', request=KeepListingSerializer,
                   responses={201: KeptListingSerializer, 200: KeptListingSerializer,
                              400: OpenApiResponse(description='Field errors'),
                              404: OpenApiResponse(description='Lead or listing not found')})
    def post(self, request, pk):
        from django.db.models import Q

        from apps.properties.models import Property
        from apps.properties.public_listings import safe_images
        lead = _lead(request, pk)
        body = KeepListingSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        allowed = Property.objects.visible_to(lead.organization_id)
        if lead.organization_id:
            allowed = Property.objects.filter(Q(pk__in=allowed.values('pk')) | Q(organization_id=lead.organization_id))
        listing = allowed.filter(pk=body.validated_data['property']).first()
        if listing is None:
            raise exceptions.ValidationError({'property': ['Not a listing you can keep for this lead.']})
        created = False
        try:
            with transaction.atomic():
                kept, created = LeadListing.objects.get_or_create(
                    lead=lead, property=listing,
                    defaults={'added_by': request.user, 'note': body.validated_data.get('note', '')})
        except IntegrityError:                          # kept at the same moment by someone else
            kept = LeadListing.objects.get(lead=lead, property=listing)
        prefetch_related_objects([listing], safe_images())
        shown = set(Property.objects.visible_to(lead.organization_id).filter(pk=listing.pk)
                    .values_list('pk', flat=True))
        kept.property = listing
        return Response(KeptListingSerializer(_row(kept, request, shown)).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class LeadListingDetailView(APIView):
    permission_classes = [IsDashboardUser]

    @extend_schema(operation_id='leads_listings_remove', request=None,
                   responses={204: None, 404: OpenApiResponse(description='Not kept for this lead')})
    def delete(self, request, pk, property_id):
        lead = _lead(request, pk)
        deleted, _ = LeadListing.objects.filter(lead=lead, property_id=property_id).delete()
        if not deleted:
            raise exceptions.NotFound('This listing is not kept for this lead.')
        return Response(status=status.HTTP_204_NO_CONTENT)
