"""
Billing admin (FBG-040): manual invoices (bank transfers, PK) and an organization's billing
state, for super/billing admins (``PlatformBilling``, role matrix §4.3 ``admin.billing``).

* ``GET  billing/admin/invoices/?organization=&from=&to=&limit=&offset=``
* ``POST billing/admin/invoices/ {organization_id, plan, amount, currency, reference, months, note, paid_at}``
  → records the payment and activates the plan (``manual.record_invoice``); 400 ``billing.invoice_invalid``
* ``GET  billing/admin/invoices/{id}/`` · ``PATCH`` ``{note}`` only: an invoice is a financial
  record, so amount/plan/period never change (record a correcting invoice instead), and none is deleted.
* ``GET  billing/admin/organizations/{id}/`` → plan, its limits and usage (FBG-168), subscription, gateway
  and recent invoices.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import ApiError
from apps.core.permissions import PlatformBilling

from . import openapi as API
from .models import ManualInvoice


class ManualInvoiceSerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    recorded_by_name = serializers.CharField(source='recorded_by.name', read_only=True, allow_null=True)

    class Meta:
        model = ManualInvoice
        fields = ('id', 'organization_id', 'organization_name', 'plan', 'amount', 'currency', 'reference',
                  'period_start', 'period_end', 'paid_at', 'recorded_by_name', 'note', 'created_at')
        read_only_fields = fields


class InvoiceCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    plan = serializers.CharField(max_length=30)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'))
    currency = serializers.CharField(max_length=3)
    reference = serializers.CharField(max_length=100)
    months = serializers.IntegerField(min_value=1, max_value=24, default=1)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    paid_at = serializers.DateTimeField(required=False)


class InvoiceListView(APIView):
    permission_classes = [PlatformBilling]

    # FBG-167: a page, not a list (the operation keeps its name)
    @extend_schema(operation_id='billing_admin_invoices_list',
                   parameters=[OpenApiParameter('organization', OpenApiTypes.UUID), OpenApiParameter('from', str),
                               OpenApiParameter('to', str), OpenApiParameter('limit', int),
                               OpenApiParameter('offset', int)],
                   responses={200: inline_serializer('ManualInvoicePage', {
                       'count': serializers.IntegerField(), 'limit': serializers.IntegerField(),
                       'offset': serializers.IntegerField(), 'results': ManualInvoiceSerializer(many=True)}),
                       400: API.ERROR})
    def get(self, request):
        from apps.core.query_params import limit_offset
        from apps.leads.list_filters import _when
        qs = ManualInvoice.objects.select_related('organization', 'recorded_by').order_by('-paid_at', '-pk')
        p = request.query_params
        if p.get('organization'):
            try:
                qs = qs.filter(organization_id=uuid.UUID(p['organization']))
            except ValueError:
                raise serializers.ValidationError({'organization': ['Not an organization id.']}) from None
        if (start := _when(p, 'from')) is not None:
            qs = qs.filter(paid_at__gte=start)
        if (end := _when(p, 'to')) is not None:
            qs = qs.filter(paid_at__lt=end)
        limit, offset = limit_offset(p, default=50, maximum=200)
        return Response({'count': qs.count(), 'limit': limit, 'offset': offset,
                         'results': ManualInvoiceSerializer(qs[offset:offset + limit], many=True).data})

    @extend_schema(request=InvoiceCreateSerializer, responses={201: ManualInvoiceSerializer})
    def post(self, request):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.db import IntegrityError
        from apps.organizations.models import Organization
        from .manual import InvoiceError, record_invoice
        body = InvoiceCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        org = get_object_or_404(Organization, pk=d['organization_id'])
        try:
            inv = record_invoice(org, plan=d['plan'], amount=d['amount'], currency=d['currency'],
                                 reference=d['reference'], months=d['months'], by=request.user, note=d['note'],
                                 paid_at=d.get('paid_at'))
        except DjangoValidationError as exc:
            if 'reference' in getattr(exc, 'message_dict', {}):
                raise ApiError('That reference was already recorded.', 'billing.invoice_duplicate', 409) from None
            raise ApiError(str(exc.messages[0]), 'billing.invoice_invalid', 400) from None
        except InvoiceError as exc:
            raise ApiError(str(getattr(exc, 'messages', [exc])[0]), 'billing.invoice_invalid', 400) from None
        except IntegrityError:
            raise ApiError('That reference was already recorded.', 'billing.invoice_duplicate', 409) from None
        return Response(ManualInvoiceSerializer(inv).data, status=201)


class InvoiceDetailView(APIView):
    permission_classes = [PlatformBilling]

    def _get(self, pk):
        return get_object_or_404(ManualInvoice.objects.select_related('organization', 'recorded_by'), pk=pk)

    @extend_schema(responses=ManualInvoiceSerializer)
    def get(self, request, pk):
        return Response(ManualInvoiceSerializer(self._get(pk)).data)

    @extend_schema(request=inline_serializer('InvoiceNoteRequest', {
        'note': serializers.CharField(max_length=500, allow_blank=True)}),
        responses={200: ManualInvoiceSerializer, 400: API.ERROR})
    def patch(self, request, pk):
        inv = self._get(pk)
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {'note'}:
            raise ApiError('Only the note can change; record a correcting invoice instead.',
                           'billing.invoice_immutable', 400)
        inv.note = str(data.get('note') or '')[:500]
        inv.save(update_fields=['note'])
        from apps.core.models import AuditLog
        AuditLog.objects.create(actor=request.user, action=AuditLog.Action.UPDATE, target_model='ManualInvoice',
                                target_id=str(inv.pk), detail='Note edited')
        return Response(ManualInvoiceSerializer(inv).data)


class _SubscriptionStateSerializer(serializers.Serializer):
    plan = serializers.CharField()
    status = serializers.CharField()
    current_period_end = serializers.DateTimeField(allow_null=True)
    cancel_at_period_end = serializers.BooleanField()
    stripe = serializers.BooleanField()


class OrgBillingStateSerializer(serializers.Serializer):
    """Schema of ``GET billing/admin/organizations/{id}/`` (FBG-040)."""
    organization_id = serializers.UUIDField()
    name = serializers.CharField()
    plan = serializers.CharField()
    market = serializers.CharField(allow_null=True)
    gateway = serializers.CharField(allow_null=True)
    currency = serializers.CharField(allow_null=True)
    subscription = _SubscriptionStateSerializer(allow_null=True)
    invoices = ManualInvoiceSerializer(many=True)
    limits = API.BillingPlanLimits()
    usage = API.BillingUsageMeters()


class OrgBillingStateView(APIView):
    permission_classes = [PlatformBilling]

    @extend_schema(responses={200: OrgBillingStateSerializer})
    def get(self, request, pk):
        from apps.organizations.models import Organization
        from .manual import currency_of, gateway_for, market_of
        from .models import OrgSubscription
        org = get_object_or_404(Organization, pk=pk)
        sub = OrgSubscription.objects.filter(organization=org).first()
        recent = ManualInvoice.objects.filter(organization=org).select_related('recorded_by').order_by('-paid_at')[:10]
        from .usage import plan_usage
        usage = plan_usage(org)
        from .manual import open_request, request_payload
        return Response({
            'invoice_request': request_payload(open_request(org)),                  # UX-J11
            'limits': usage['limits'], 'usage': usage['usage'],
            'organization_id': str(org.pk), 'name': org.name, 'plan': org.plan, 'market': market_of(org),
            'gateway': gateway_for(org, ''), 'currency': currency_of(org),
            'subscription': None if sub is None else {
                'plan': sub.plan, 'status': sub.status, 'current_period_end': sub.current_period_end,
                'cancel_at_period_end': sub.cancel_at_period_end, 'stripe': bool(sub.stripe_subscription_id)},
            'invoices': ManualInvoiceSerializer(recent, many=True).data,
        })


class InvoiceRequestListView(APIView):
    """UX-J11: ``GET billing/admin/invoice-requests/`` — open invoice requests, oldest first (at most 200):
    ``[{id, organization_id, organization_name, plan, status, requested_at, requested_by_name, currency, amount}]``."""
    permission_classes = [PlatformBilling]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        from .manual import catalogue_amount, currency_of, request_payload
        from .models import InvoiceRequest
        qs = (InvoiceRequest.objects.select_related('organization', 'requested_by')
              .filter(status=InvoiceRequest.Status.OPEN).order_by('requested_at')[:200])
        out = []
        for r in qs:
            cur = currency_of(r.organization)
            out.append({**request_payload(r), 'organization_id': str(r.organization_id),
                        'organization_name': r.organization.name, 'currency': cur,
                        'amount': catalogue_amount(r.plan, cur)})
        return Response(out)

