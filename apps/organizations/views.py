from apps.compliance.parsers import MaskedFormParser, MaskedMultiPartParser
from apps.properties.taxonomy import property_type_expression  # T-1070g
import datetime
import logging

from django.db.models import Avg, Count, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from apps.core.parsers import ObjectJSONParser as JSONParser   # QA-BE-005

from .models import Organization, OrganizationConfig, OrganizationInvite, OrganizationMembership
from .serializers import (
    OrgInviteResponseSerializer, OrgInviteSerializer, OrgMemberInviteSerializer, OrgMemberSerializer, OrgMemberUpdateSerializer,
    OwnershipTransferRequestSerializer, OwnershipTransferResponseSerializer,
    OrganizationListSerializer, OrganizationDetailSerializer, OrganizationSelfSerializer,
    OrgRegistrationSerializer, OrgRegistrationOTPVerifySerializer,
)
from apps.core.errors import ApiError
from apps.core.permissions import IsAdminOrOrgAdmin, PlatformOrgsRead, PlatformOrgsWrite
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as drf_serializers
from . import openapi as API
from .services import OrgConfigService
from apps.agents.serializers import (  # FBG-175
    OrgApplicationApproveResponseSerializer, OrgApplicationRejectSerializer, OrgApplicationSerializer,
)

logger = logging.getLogger(__name__)


class OrganizationListView(APIView):
    """
    GET  /api/v1/organizations/  — list all (admin) or own org (developer)
    POST /api/v1/organizations/  — create new org (admin only)
    """
    permission_classes = [IsAuthenticated]
    parser_classes     = [MaskedMultiPartParser, MaskedFormParser, JSONParser]

    @API.org_list
    def get(self, request):
        role = request.user.role
        if role == 'admin':
            if err := _platform_refusal(request.user, *_ORG_READ_ROLES):
                return err
            qs = Organization.objects.all()
        else:
            # FBG-001: every organization the caller is an active member of, whatever the
            # account type (T-1032b: owners included through their owner membership).
            qs = Organization.objects.filter(memberships__user=request.user, memberships__is_active=True).distinct()

        search = request.query_params.get('search', '').strip()
        if search:
            qs = qs.filter(name__icontains=search)

        is_active = request.query_params.get('is_active')
        if is_active == 'true':
            qs = qs.filter(is_active=True)
        elif is_active == 'false':
            qs = qs.filter(is_active=False)

        qs = qs.order_by('-created_at')

        from rest_framework.pagination import PageNumberPagination
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(qs, request)
        serializer = OrganizationListSerializer(page, many=True, context=OrganizationListSerializer.totals(page))
        return paginator.get_paginated_response(serializer.data)

    @API.org_create
    def post(self, request):
        if request.user.role != 'admin':
            return Response(
                {'detail': 'Only platform admins can create organizations.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if err := _platform_refusal(request.user, 'ops_admin'):                            # FBG-108
            return err
        serializer = OrganizationDetailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = serializer.save()
        from apps.core.models import AuditLog
        _org_audit(request, org, AuditLog.Action.CREATE, f'Organization created: {org.name}')
        logger.info(f"Organization created: {org.id} '{org.name}' by admin {request.user.id}")
        return Response(OrganizationDetailSerializer(org).data, status=status.HTTP_201_CREATED)


_ORG_READ_ROLES = ('ops_admin', 'compliance_admin', 'billing_admin', 'support_admin')   # matrix §5.2 (FBG-108)


def _platform_refusal(user, *roles):
    """403 for a platform admin whose sub-role may not do this (FBG-108); None otherwise."""
    from apps.core.permissions import is_platform_role
    if user.role == 'admin' and not is_platform_role(user, *roles):
        return Response({'detail': 'Your platform role does not allow this.', 'code': 'platform.role_refused'},
                        status=status.HTTP_403_FORBIDDEN)
    return None


def _org_audit(request, org, action, detail, before=None, after=None):
    from apps.core.models import AuditLog
    AuditLog.log(actor=request.user, action=action, target=org, detail=detail, before=before, after=after,
                 request=request)


def _reason(request, *, required=True):
    reason = ' '.join(str((request.data or {}).get('reason') or '').split())[:500]
    if required and not reason:
        return None, Response({'detail': 'Give a reason.', 'code': 'organizations.reason_required'},
                              status=status.HTTP_400_BAD_REQUEST)
    return reason, None


# Ownership and verification were always refused; the others used to be writable (FBG-073) and are ignored.
_PLATFORM_FIELDS = {'admin_user', 'is_verified'}


def _platform_fields_refused(request):
    if request.user.role != 'admin' and _PLATFORM_FIELDS & set(request.data.keys()):
        return Response({'detail': 'Only platform admins can change admin_user or is_verified.'},
                        status=status.HTTP_403_FORBIDDEN)
    return None


def _org_serializer(request):
    """Platform admins write every field; an organization's own people its profile only (FBG-073)."""
    return OrganizationDetailSerializer if request.user.role == 'admin' else OrganizationSelfSerializer


_AUDITED_ORG_FIELDS = {'is_verified', 'is_active', 'plan', 'org_type', 'country', 'admin_user', 'name'}


def _org_values(org, fields) -> dict:
    return {f: str(org.admin_user_id if f == 'admin_user' else getattr(org, f)) for f in fields}


class OrganizationDetailView(APIView):
    """
    GET    /api/v1/organizations/<id>/  — detail
    PATCH  /api/v1/organizations/<id>/  — update (admin or org admin)
    DELETE /api/v1/organizations/<id>/  — delete (admin only)
    """
    permission_classes = [IsAuthenticated, IsAdminOrOrgAdmin]
    parser_classes     = [MaskedMultiPartParser, MaskedFormParser, JSONParser]

    def _get_org(self, pk, user):
        try:
            org = Organization.objects.get(pk=pk)
        except Organization.DoesNotExist:
            return None, Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Object-level permission: admin sees all, anyone else what they administer (the membership
        # decides; checking only ``developer`` accounts let the others open any organization).
        from apps.core.permissions import _membership_role_by_id
        if user.role != 'admin' and _membership_role_by_id(user, org.pk) not in ('owner', 'org_admin'):
            return None, Response(status=status.HTTP_403_FORBIDDEN)

        return org, None

    @API.org_detail
    def get(self, request, pk):
        if err := _platform_refusal(request.user, *_ORG_READ_ROLES):                       # FBG-108
            return err
        org, err = self._get_org(pk, request.user)
        if err:
            return err
        return Response(OrganizationDetailSerializer(org).data)

    @API.org_update
    def patch(self, request, pk):
        if err := _platform_refusal(request.user, 'ops_admin'):                            # FBG-108
            return err
        org, err = self._get_org(pk, request.user)
        if err:
            return err

        if err := _platform_fields_refused(request):
            return err
        serializer = _org_serializer(request)(org, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        tracked = [f for f in serializer.validated_data if f in _AUDITED_ORG_FIELDS]
        before = _org_values(org, tracked)
        serializer.save()
        if request.user.role == 'admin' and tracked:
            after = _org_values(org, tracked)
            if after != before:
                from apps.core.models import AuditLog
                _org_audit(request, org, AuditLog.Action.UPDATE,
                           f'Organization changed by platform admin: {", ".join(sorted(tracked))}', before, after)
        logger.info(f"Organization updated: {org.id} by user {request.user.id}")
        return Response(OrganizationDetailSerializer(org).data)

    @API.org_delete
    def delete(self, request, pk):
        if request.user.role != 'admin':
            return Response(
                {'detail': 'Only platform admins can delete organizations.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if err := _platform_refusal(request.user, 'ops_admin'):                            # FBG-108
            return err
        org, err = self._get_org(pk, request.user)
        if err:
            return err
        org_name = org.name
        from apps.core.models import AuditLog
        _org_audit(request, org, AuditLog.Action.DELETE, f'Organization deleted: {org_name}')
        org.delete()
        logger.info(f"Organization deleted: '{org_name}' by admin {request.user.id}")
        return Response(status=status.HTTP_204_NO_CONTENT)


class OrganizationMeView(APIView):
    """
    GET  /api/v1/organizations/me/  — returns the calling developer's organization
    PATCH /api/v1/organizations/me/ — update own organization
    """
    permission_classes = [IsAuthenticated]
    parser_classes     = [MaskedMultiPartParser, MaskedFormParser, JSONParser]

    def _get_own_org(self, user):
        """
        FBG-072: the active organization when the caller is its owner or org admin, whatever the
        account type. Never another organization the caller happens to own.
        """
        from apps.core.permissions import get_active_membership, get_admin_org
        org = get_admin_org(user)
        if org is not None:
            return org, None
        if get_active_membership(user) is not None:
            return None, Response({'detail': 'Only the organization\'s owners and admins manage its profile.'},
                                  status=status.HTTP_403_FORBIDDEN)
        return None, Response(
            {'detail': 'No organization linked to your account.'},
            status=status.HTTP_404_NOT_FOUND,
        )

    @API.me
    def get(self, request):
        org, err = self._get_own_org(request.user)
        if err:
            return err
        return Response(OrganizationDetailSerializer(org).data)

    @API.me_update
    def patch(self, request, *args, **kwargs):
        org, err = self._get_own_org(request.user)
        if err:
            return err
        if err := _platform_fields_refused(request):
            return err
        serializer = _org_serializer(request)(org, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(OrganizationDetailSerializer(org).data)


def _config_values(data) -> dict:
    """{key: 'true'|'false'} from a config PATCH body, checked before anything is written.

    A frozen key (``OrganizationConfig.PLATFORM_ONLY_KEYS``) may be set to false or reset, never on: the
    gates read the platform value only, so an organization "on" would claim a feature it does not have
    (KI-128). Whoever lifts the freeze does it on the platform config.
    """
    values = {key: 'true' if str(raw).lower() in ('true', '1', 'yes') else 'false' for key, raw in data.items()}
    refused = sorted(k for k, v in values.items() if v == 'true' and k in OrganizationConfig.PLATFORM_ONLY_KEYS)
    if refused:
        raise ApiError(f"{', '.join(refused)} can only be switched on for the whole platform, "
                       'not for one organization.', 'organizations.platform_only_key', 400)
    return values


class OrgConfigView(APIView):
    """
    GET  /api/v1/organizations/me/config/  — org feature flags (org overrides + platform fallback)
    PATCH /api/v1/organizations/me/config/ — set org-level feature flag overrides
    DELETE /api/v1/organizations/me/config/<key>/ — reset key to platform default
    """
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'patch', 'head', 'options']      # DELETE lives on OrgConfigKeyView

    def _get_org(self, user):
        # FBG-072: the membership decides, not the account type.
        from apps.core.permissions import get_active_membership, get_admin_org
        org = get_admin_org(user)
        if org is None:
            if get_active_membership(user) is not None:
                return None, Response(status=status.HTTP_403_FORBIDDEN)
            return None, Response(
                {'detail': 'No organization linked to your account.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return org, None

    @API.config
    def get(self, request):
        org, err = self._get_org(request.user)
        if err:
            return err
        features = OrgConfigService.get_features(org)
        overrides = set(
            OrganizationConfig.objects.filter(organization=org).values_list('key', flat=True)
        )
        return Response({
            'features': features,
            'overrides': list(overrides),
            'allowed_keys': sorted(OrganizationConfig.ALLOWED_KEYS),
            'platform_only_keys': sorted(OrganizationConfig.PLATFORM_ONLY_KEYS),
        })

    @API.config_update
    def patch(self, request):
        org, err = self._get_org(request.user)
        if err:
            return err

        invalid = set(request.data.keys()) - OrganizationConfig.ALLOWED_KEYS
        if invalid:
            return Response(
                {'detail': f"Invalid keys: {sorted(invalid)}. Allowed: {sorted(OrganizationConfig.ALLOWED_KEYS)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        for key, value in _config_values(request.data).items():
            OrgConfigService.set(org, key, value, user=request.user)

        features = OrgConfigService.get_features(org)
        return Response({'features': features})

    @API.config_reset
    def delete(self, request, key):
        org, err = self._get_org(request.user)
        if err:
            return err
        if key not in OrganizationConfig.ALLOWED_KEYS:
            return Response(
                {'detail': f"'{key}' is not an overridable key."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        OrgConfigService.reset(org, key)
        return Response({'detail': f"'{key}' reset to platform default."})


class AdminOrgConfigView(APIView):
    """
    GET/PATCH /api/v1/organizations/{pk}/config/
    DELETE    /api/v1/organizations/{pk}/config/{key}/
    Admin-only: read and override feature flags for any org.
    """
    permission_classes = [PlatformOrgsWrite]
    http_method_names = ['get', 'patch', 'head', 'options']      # DELETE lives on AdminOrgConfigKeyView

    def _get_org(self, pk):
        try:
            return Organization.objects.get(pk=pk), None
        except Organization.DoesNotExist:
            return None, Response({'detail': 'Organization not found.'}, status=status.HTTP_404_NOT_FOUND)

    @API.config
    def get(self, request, pk, key=None):
        org, err = self._get_org(pk)
        if err:
            return err
        features = OrgConfigService.get_features(org)
        overrides = set(
            OrganizationConfig.objects.filter(organization=org).values_list('key', flat=True)
        )
        return Response({
            'features': features,
            'overrides': list(overrides),
            'allowed_keys': sorted(OrganizationConfig.ALLOWED_KEYS),
            'platform_only_keys': sorted(OrganizationConfig.PLATFORM_ONLY_KEYS),
        })

    @API.config_update
    def patch(self, request, pk, key=None):
        org, err = self._get_org(pk)
        if err:
            return err
        invalid = set(request.data.keys()) - OrganizationConfig.ALLOWED_KEYS
        if invalid:
            return Response(
                {'detail': f"Invalid keys: {sorted(invalid)}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for k, value in _config_values(request.data).items():
            OrgConfigService.set(org, k, value, user=request.user)
        features = OrgConfigService.get_features(org)
        return Response({'features': features})

    @API.config_reset
    def delete(self, request, pk, key):
        org, err = self._get_org(pk)
        if err:
            return err
        if key not in OrganizationConfig.ALLOWED_KEYS:
            return Response(
                {'detail': f"'{key}' is not an overridable key."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        OrgConfigService.reset(org, key)
        return Response({'detail': f"'{key}' reset to platform default."})


class OrgConfigKeyView(OrgConfigView):
    """``me/config/<key>/``: reset one key. One view used to serve both routes (GET/PATCH here were 500s)."""
    http_method_names = ['delete', 'options']


class AdminOrgConfigKeyView(AdminOrgConfigView):
    """``<pk>/config/<key>/``: reset one key (DELETE on the collection route was a 500)."""
    http_method_names = ['delete', 'options']


class OrgDashboardView(APIView):
    """
    GET /api/v1/organizations/me/dashboard/
    Overview stats for the org admin's dashboard.
    Scoped strictly to the calling user's organization.
    """
    permission_classes = [IsAuthenticated]

    @API.dashboard
    def get(self, request):
        # FBG-009: staff and viewers of the active organization read its aggregates.
        from apps.core.scope import STAFF, VIEWER, membership_context, org_for_roles
        org = org_for_roles(request.user, STAFF + (VIEWER,))
        if org is None:
            if membership_context(request.user)[0] is not None:
                return Response(status=status.HTTP_403_FORBIDDEN)
            return Response({'detail': 'No organization linked.'}, status=status.HTTP_404_NOT_FOUND)

        from apps.leads.models import Lead
        from apps.agents.models import Agent
        from apps.properties.models import Property

        leads      = Lead.objects.filter(organization=org)
        agents     = Agent.objects.filter(organization=org, is_active=True)
        properties = Property.objects.filter(organization=org, is_active=True)

        now      = timezone.now()
        week_ago = now - datetime.timedelta(days=7)

        total_leads     = leads.count()
        hot_leads       = leads.filter(score__gte=70).count()
        new_this_week   = leads.filter(created_at__gte=week_ago).count()
        routing_queue   = leads.filter(routing_state='org_queue').count()
        active_agents   = agents.count()
        pending_agents  = Agent.objects.filter(organization=org, registration_status='pending').count()
        total_inventory = properties.count()
        verified_props  = properties.filter(legal_status='verified').count()
        avg_ai_score    = properties.aggregate(avg=Avg('ai_score'))['avg'] or 0

        by_status = dict(
            leads.values_list('status').annotate(c=Count('id')).values_list('status', 'c')
        )
        by_intent = dict(
            leads.values_list('intent').annotate(c=Count('id')).values_list('intent', 'c')
        )
        by_prop_type = dict(
            properties.annotate(ptype=property_type_expression()).values_list('ptype').annotate(c=Count('id')).values_list('ptype', 'c')
        )

        return Response({
            'leads': {
                'total':          total_leads,
                'hot':            hot_leads,
                'new_this_week':  new_this_week,
                'routing_queue':  routing_queue,
                'by_status':      by_status,
                'by_intent':      by_intent,
            },
            'agents': {
                'active':  active_agents,
                'pending': pending_agents,
            },
            'inventory': {
                'total':         total_inventory,
                'verified':      verified_props,
                'avg_ai_score':  round(avg_ai_score, 1),
                'by_type':       by_prop_type,
            },
        })


class OrgAIStatsView(APIView):
    """
    GET /api/v1/organizations/me/ai-stats/
    AI performance metrics for the org: routing queue depth, hot lead identification,
    chat success rate, and a snapshot of recent AI-handled conversations.
    """
    permission_classes = [IsAuthenticated]

    @API.ai_stats
    def get(self, request):
        # FBG-009: owners/org admins, and viewers (aggregates only: no conversation snapshot).
        from apps.core.scope import ADMINS, VIEWER, membership_context, org_for_roles
        org = org_for_roles(request.user, ADMINS + (VIEWER,))
        if org is None:
            if membership_context(request.user)[0] is not None:
                return Response(status=status.HTTP_403_FORBIDDEN)
            return Response({'detail': 'No organization linked.'}, status=status.HTTP_404_NOT_FOUND)
        aggregates_only = membership_context(request.user)[1] == VIEWER

        from apps.leads.models import Lead, ConversationMessage

        now      = timezone.now()
        week_ago = now - datetime.timedelta(days=7)

        leads = Lead.objects.filter(organization=org)

        total_leads     = leads.count()
        hot_leads       = leads.filter(score__gte=70).count()
        routing_queue   = leads.filter(routing_state='org_queue').count()
        agent_assigned  = leads.filter(routing_state='agent_assigned').count()
        qualified_leads = leads.filter(status='qualified').count()

        # Leads that have at least one inbound WhatsApp message
        leads_with_convos = leads.filter(
            messages__direction='inbound'
        ).distinct().count()

        # Chat success rate: qualified or hot leads with conversations / all leads with conversations
        converted_with_convos = leads.filter(
            Q(status='qualified') | Q(score__gte=70),
            messages__direction='inbound',
        ).distinct().count()

        chat_success_rate = (
            round(converted_with_convos / leads_with_convos * 100, 1)
            if leads_with_convos > 0 else 0.0
        )

        new_this_week = leads.filter(created_at__gte=week_ago).count()

        from apps.leads.privacy import prefetch_lead
        # Recent conversation snapshot: last 15 inbound messages across org leads
        recent_messages = (
            ConversationMessage.objects
            .filter(Q(enquiry__isnull=True) | Q(enquiry__organization=org),
                    lead__organization=org, direction='inbound')
            .prefetch_related(prefetch_lead())
            .order_by('-created_at')[:15]
        )

        from apps.leads.manual import person_name
        from apps.leads.privacy import phone as lead_phone
        if aggregates_only:
            recent_messages = []
        conversations = [
            {
                'lead_id':    str(m.lead_id),
                'lead_phone': lead_phone(m.lead),
                'lead_name':  person_name(m.lead) if m.lead_id else None,
                'lead_score': m.lead.score,
                'lead_status': m.lead.status,
                'message_preview': m.body[:120],
                'channel':    m.channel,
                'created_at': m.created_at.isoformat(),
            }
            for m in recent_messages
        ]

        return Response({
            'summary': {
                'total_leads':        total_leads,
                'hot_leads':          hot_leads,
                'routing_queue':      routing_queue,
                'agent_assigned':     agent_assigned,
                'qualified_leads':    qualified_leads,
                'new_this_week':      new_this_week,
                'leads_with_convos':  leads_with_convos,
                'chat_success_rate':  chat_success_rate,
            },
            'recent_conversations': conversations,
        })


class OrganizationSuspendView(APIView):
    """POST /api/v1/organizations/{id}/suspend/ — admin only."""
    permission_classes = [IsAuthenticated, PlatformOrgsWrite]

    @API.suspend
    def post(self, request, pk):
        try:
            org = Organization.objects.get(pk=pk)
        except Organization.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        if not org.is_active:
            return Response(
                {'detail': 'Organization is already suspended.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason, err = _reason(request)                                                   # FBG-108
        if err:
            return err
        org.is_active = False
        org.save(update_fields=['is_active'])
        from apps.core.models import AuditLog
        _org_audit(request, org, AuditLog.Action.BAN, f'Organization suspended: {reason}',
                   {'is_active': True}, {'is_active': False})
        logger.info(f"Organization suspended: {org.id} '{org.name}' by admin {request.user.id}")
        return Response(OrganizationDetailSerializer(org).data)


class OrganizationActivateView(APIView):
    """POST /api/v1/organizations/{id}/activate/ — admin only."""
    permission_classes = [IsAuthenticated, PlatformOrgsWrite]

    @API.activate
    def post(self, request, pk):
        try:
            org = Organization.objects.get(pk=pk)
        except Organization.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        if org.is_active:
            return Response(
                {'detail': 'Organization is already active.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason, err = _reason(request)                                                   # FBG-108
        if err:
            return err
        org.is_active = True
        org.save(update_fields=['is_active'])
        from apps.core.models import AuditLog
        _org_audit(request, org, AuditLog.Action.UPDATE, f'Organization activated: {reason}',
                   {'is_active': False}, {'is_active': True})
        logger.info(f"Organization activated: {org.id} '{org.name}' by admin {request.user.id}")
        return Response(OrganizationDetailSerializer(org).data)


class OrgRegistrationView(APIView):
    """
    POST /api/v1/organizations/register/
    Public self-service endpoint — no auth required.

    Creates User(role=developer) + Organization(plan=trial, is_verified=True)
    + OrganizationMembership(role=owner), then issues an OTP for phone
    verification.  Returns {otp_required: true, phone} so the client can
    present the OTP entry screen.
    """
    permission_classes = []
    authentication_classes = []

    @API.register
    def post(self, request):
        serializer = OrgRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data

        from django.db import transaction as db_transaction
        from apps.users.models import User
        from apps.users.services import OTPService

        with db_transaction.atomic():
            user = User.objects.create_user(
                phone=d['phone'],
                email=d['email'],
                password=d['password'],
                name=d['admin_name'],
                role=User.Role.DEVELOPER,
                is_active=True,
                is_phone_verified=False,
            )
            org = Organization.objects.create(
                name=d['org_name'],
                org_type=d['org_type'],
                country=d['country'],
                plan=Organization.Plan.TRIAL,
                is_verified=True,
            )
            # T-1032b: ownership is the owner membership; admin_user follows.
            from .membership import set_owner
            set_owner(org, user)

        try:
            otp = OTPService.issue(d['phone'], purpose='org_registration')
            from apps.notifications.delivery import enqueue_otp
            enqueue_otp(otp)
        except Exception:
            logger.warning("OTP dispatch failed for org registration phone %s", d['phone'])

        logger.info("Org registration initiated: org=%s user=%s", org.id, user.id)
        return Response(
            {'otp_required': True, 'phone': d['phone']},
            status=status.HTTP_201_CREATED,
        )


class OrgRegistrationOTPVerifyView(APIView):
    """
    POST /api/v1/organizations/register/verify-otp/
    Public — no auth required.

    Verifies the OTP issued during org registration, marks the user's phone as
    verified, and issues httpOnly auth cookies so the user lands directly in
    their org dashboard without a separate login step.
    """
    permission_classes = []
    authentication_classes = []

    @API.register_verify
    def post(self, request):
        serializer = OrgRegistrationOTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = serializer.validated_data['phone']
        code  = serializer.validated_data['code']

        from apps.users.services import OTPService
        from apps.users.models import User
        try:
            OTPService.verify(phone, code, purpose='org_registration')
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        user = User.objects.filter(phone=phone).first()
        if not user:
            return Response({'detail': 'User not found.'}, status=status.HTTP_400_BAD_REQUEST)

        user.is_phone_verified = True
        user.save(update_fields=['is_phone_verified'])
        from .membership import claim_invites              # FBG-075
        claim_invites(user)

        from apps.users.mfa import login_response       # T-1011: owners need MFA
        from apps.users.serializers import UserSerializer
        logger.info("Org registration OTP verified, user auto-logged in: user=%s", user.id)
        return login_response(user, UserSerializer(user).data, request=request)


def _member_payload(m, user=None, *, contact=True):
    user = user or m.user
    agent = getattr(user, 'agent_profile', None)
    return {
        'id': str(m.id),
        'user_id': str(user.pk),
        'user_phone': user.phone if contact else None,
        'user_name': getattr(user, 'name', None),
        'role': m.role,
        'employment_type': m.employment_type,
        'is_active': m.is_active,
        'joined_at': m.joined_at.isoformat(),
        'agent_id': getattr(agent, 'pk', None),
    }


class AdminOrgMembersView(APIView):
    """
    GET /organizations/{id}/members/ — platform admins read another organization's members, so the
    console can pick a ``membership_id`` for ``{id}/ownership/transfer/`` (FBG-108). Phone numbers
    only for super/ops admins.
    """
    permission_classes = [IsAuthenticated, PlatformOrgsRead]

    @extend_schema(parameters=[OpenApiParameter('page', int)],
                   responses={200: inline_serializer('AdminOrgMemberPage', {
                       'count': drf_serializers.IntegerField(),
                       'next': drf_serializers.URLField(allow_null=True),
                       'previous': drf_serializers.URLField(allow_null=True),
                       'results': inline_serializer('AdminOrgMember', {
                           'id': drf_serializers.CharField(), 'user_id': drf_serializers.CharField(),
                           'user_phone': drf_serializers.CharField(allow_null=True),
                           'user_name': drf_serializers.CharField(allow_null=True),
                           'role': drf_serializers.CharField(), 'employment_type': drf_serializers.CharField(),
                           'is_active': drf_serializers.BooleanField(), 'joined_at': drf_serializers.DateTimeField(),
                           'agent_id': drf_serializers.CharField(allow_null=True)}, many=True)}),
                       404: OpenApiResponse(description='Unknown organization')})
    def get(self, request, pk):
        from rest_framework.pagination import PageNumberPagination
        from apps.core.permissions import is_platform_role
        if not Organization.objects.filter(pk=pk).exists():
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        qs = (OrganizationMembership.objects.filter(organization_id=pk).select_related('user', 'user__agent_profile')
              .order_by('-is_active', 'joined_at', 'pk'))
        contact = is_platform_role(request.user, 'ops_admin')
        page = PageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response([_member_payload(m, contact=contact) for m in rows])


class _IsOrgStaff(IsAdminOrOrgAdmin):
    """Platform admin, or a STAFF role in the active organization (FBG-037)."""
    def has_permission(self, request, view):
        from apps.core.scope import STAFF, membership_context
        user = request.user
        return user.is_authenticated and (user.role == 'admin' or membership_context(user)[1] in STAFF)


class _OrgMembersBase(APIView):
    """Policy and audit live in ``apps.organizations.membership`` (ADR-020/021)."""
    permission_classes = [IsAuthenticated, IsAdminOrOrgAdmin]

    def _get_org(self, user):
        from apps.core.permissions import get_user_org
        org = get_user_org(user)
        if org is None:
            raise PermissionDenied('No organization found for this account.')
        return org

    def _get_membership(self, org, membership_id):
        try:
            return OrganizationMembership.objects.select_related('user').get(
                id=membership_id, organization=org, is_active=True)
        except OrganizationMembership.DoesNotExist:
            raise NotFound('Membership not found.')



class OrgMembershipView(_OrgMembersBase):
    """
    GET  /api/v1/organizations/me/members/ — list active members of caller's org
    POST /api/v1/organizations/me/members/ — invite an existing user into the org
    """

    def get_permissions(self):
        # FBG-037: every staff member reads the roster; only owners/org admins change it.
        if self.request.method == 'GET':
            return [IsAuthenticated(), _IsOrgStaff()]
        return super().get_permissions()

    @extend_schema(responses=OrgMemberSerializer(many=True),
                   description='Owners/org admins see phone numbers; other staff see names, roles and '
                               '`agent_id` only (FBG-037).')
    def get(self, request):
        from apps.core.scope import ADMINS, org_role
        org = self._get_org(request.user)
        from apps.agents.applications import unapproved_q
        members = OrganizationMembership.objects.filter(
            organization=org, is_active=True
        ).exclude(unapproved_q(org)).select_related('user', 'user__agent_profile').order_by('joined_at')  # FBG-175
        manager = request.user.role == 'admin' or org_role(request.user)[1] in ADMINS
        return Response([_member_payload(m, contact=manager) for m in members])

    @extend_schema(request=OrgMemberInviteSerializer, responses={201: OrgInviteSerializer})
    def post(self, request):
        """Creates a pending invitation; the user joins only after accepting (KI-041)."""
        from apps.users.models import User
        from .membership import check_invite, create_invite
        org = self._get_org(request.user)
        phone = str(request.data.get('phone', '')).strip()
        role = request.data.get('role', OrganizationMembership.Role.AGENT)
        employment_type = request.data.get('employment_type', OrganizationMembership.EmploymentType.INTERNAL)

        if not phone:
            return Response({'detail': 'phone is required.'}, status=status.HTTP_400_BAD_REQUEST)
        check_invite(request.user, org, role, employment_type)

        # FBG-075: the same answer whether or not the number has an account
        import re
        phone = re.sub(r'[\s()-]', '', phone)
        if not re.fullmatch(r'\+\d{7,15}', phone):
            return Response({'detail': 'Phone must be in E.164 format, e.g. +923001234567.'},
                            status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.filter(phone=phone).first()
        invite = create_invite(request.user, org, user, role, employment_type, phone=phone, request=request)
        return Response(OrgInviteSerializer(invite).data, status=status.HTTP_201_CREATED)


class OrgInviteListView(_OrgMembersBase):
    """GET /api/v1/organizations/me/invites/ — open invitations of the caller's org."""

    @extend_schema(responses=OrgInviteSerializer(many=True))
    def get(self, request):
        from django.utils import timezone as _tz
        from .membership import _MANAGER_ROLES, actor_role
        org = self._get_org(request.user)
        if actor_role(request.user, org.pk) not in _MANAGER_ROLES:
            raise PermissionDenied('Only organization admins can view invitations.')
        qs = (OrganizationInvite.objects.filter(organization=org, status='pending',
                                                expires_at__gt=_tz.now())
              .select_related('organization', 'invitee', 'invited_by'))
        return Response(OrgInviteSerializer(qs, many=True).data)


class OrgInviteRevokeView(_OrgMembersBase):
    """DELETE /api/v1/organizations/me/invites/{id}/ — withdraw an open invitation."""

    @extend_schema(responses={204: None})
    def delete(self, request, invite_id):
        from .membership import revoke_invite
        revoke_invite(request.user, self._get_org(request.user), invite_id, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _applications_org(user):
    """
    FBG-175: the organization whose agent applications the caller decides — owner or org admin by
    membership in the organization the request names (or a legacy developer's own); others get a coded 403.
    Platform staff decide from the console (``agents/{id}/approve|reject/``).
    """
    from apps.core.scope import ADMINS, org_role
    org, role = org_role(user)
    if org is None or role not in ADMINS:
        raise ApiError('Only organization owners and admins can review agent applications.',
                       'applications.forbidden', 403)
    return org


class OrgApplicationListView(APIView):
    """GET /api/v1/organizations/me/applications/ — pending agent applications to the organization, oldest first."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: OrgApplicationSerializer(many=True),
                              403: OpenApiResponse(description='403 `applications.forbidden`: not an owner or org admin')},
                   description='FBG-175 (Team page): applications waiting for a decision. Identity numbers are never included.')
    def get(self, request):
        from apps.agents.applications import applicants_of
        org = _applications_org(request.user)
        qs = applicants_of(org).order_by('joined_at', 'pk')
        return Response(OrgApplicationSerializer(qs, many=True).data)


class _OrgApplicationDecision(APIView):
    permission_classes = [IsAuthenticated]

    def _pending(self, request, agent_id):
        """The organization's pending application, locked for this decision (call inside a transaction)."""
        from apps.agents.models import Agent
        org = _applications_org(request.user)
        from apps.agents.applications import applicants_of
        agent = (Agent.objects.select_for_update(of=('self',)).select_related('user', 'organization')
                 .filter(pk=agent_id, organization=org).first())
        if agent is None:
            raise ApiError('Application not found.', 'applications.not_found', 404)
        if not applicants_of(org).filter(pk=agent.pk).exists():
            raise ApiError('This application has already been decided.', 'applications.not_pending', 409)
        return agent


class OrgApplicationApproveView(_OrgApplicationDecision):
    """POST /api/v1/organizations/me/applications/{id}/approve/ — the applicant joins as an agent."""

    @extend_schema(request=None, responses={
        200: OrgApplicationApproveResponseSerializer,
        402: OpenApiResponse(description='402 `plan_limit_exceeded`: no free agent seat on the plan'),
        403: OpenApiResponse(description='403 `applications.forbidden`'),
        404: OpenApiResponse(description='404 `applications.not_found`: not an application to this organization'),
        409: OpenApiResponse(description='409 `applications.not_pending`: already approved or rejected')})
    def post(self, request, agent_id):
        from django.db import transaction
        from apps.agents.applications import approve
        with transaction.atomic():
            agent = self._pending(request, agent_id)
            approve(agent, request=request, check_seats=True)
        member = OrganizationMembership.objects.filter(user_id=agent.user_id, organization_id=agent.organization_id,
                                                       is_active=True).values_list('pk', flat=True).first()
        return Response({'detail': 'Agent approved.', 'member_id': str(member) if member else None})


class OrgApplicationRejectView(_OrgApplicationDecision):
    """POST /api/v1/organizations/me/applications/{id}/reject/ — {rejection_reason}; the applicant is told why."""

    @extend_schema(request=OrgApplicationRejectSerializer, responses={
        204: None,
        400: OpenApiResponse(description='400 `applications.reason_required`'),
        403: OpenApiResponse(description='403 `applications.forbidden`'),
        404: OpenApiResponse(description='404 `applications.not_found`'),
        409: OpenApiResponse(description='409 `applications.not_pending`')})
    def post(self, request, agent_id):
        from django.db import transaction
        from apps.agents.applications import reject
        reason = str(request.data.get('rejection_reason') or '').strip()
        if not reason:
            _applications_org(request.user)          # a refusal outranks a missing field
            raise ApiError('Say why the application is not accepted.', 'applications.reason_required', 400)
        with transaction.atomic():
            agent = self._pending(request, agent_id)
            reject(agent, request=request, reason=reason[:500])
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyInvitesView(APIView):
    """GET /api/v1/organizations/invites/ — the caller's open invitations."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=OrgInviteSerializer(many=True))
    def get(self, request):
        from django.utils import timezone as _tz
        qs = (OrganizationInvite.objects.filter(invitee=request.user, status='pending',
                                                expires_at__gt=_tz.now())
              .select_related('organization', 'invitee', 'invited_by'))
        return Response(OrgInviteSerializer(qs, many=True).data)


class InviteRespondView(APIView):
    """
    POST /api/v1/organizations/invites/{id}/accept/
    POST /api/v1/organizations/invites/{id}/decline/
    Only the invitee can respond; another user's invite id → 404.
    """
    permission_classes = [IsAuthenticated]
    accept = True

    @extend_schema(request=None, responses=OrgInviteResponseSerializer)
    def post(self, request, invite_id):
        from .membership import respond_to_invite
        invite, membership = respond_to_invite(request.user, invite_id, accept=self.accept,
                                               request=request)
        if self.accept and membership is None:
            return Response({'detail': 'This invitation is no longer valid.',
                             'invite': OrgInviteSerializer(invite).data},
                            status=status.HTTP_409_CONFLICT)
        return Response({'invite': OrgInviteSerializer(invite).data,
                         'membership': _member_payload(membership) if membership else None})



class OrgMembershipDetailView(_OrgMembersBase):
    """
    PATCH  /api/v1/organizations/me/members/{id}/ — change a member's role / employment type
    DELETE /api/v1/organizations/me/members/{id}/ — deactivate a membership
    """

    @extend_schema(request=OrgMemberUpdateSerializer, responses=OrgMemberSerializer)
    def patch(self, request, membership_id):
        from .membership import change_role
        org = self._get_org(request.user)
        membership = self._get_membership(org, membership_id)
        role = request.data.get('role')
        if not role:
            return Response({'detail': 'role is required.'}, status=status.HTTP_400_BAD_REQUEST)
        membership = change_role(request.user, membership, role,
                                 request.data.get('employment_type') or None, request=request)
        return Response(_member_payload(membership))

    @extend_schema(responses={204: None})
    def delete(self, request, membership_id):
        from .membership import remove_member
        org = self._get_org(request.user)
        membership = self._get_membership(org, membership_id)
        remove_member(membership, actor=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class OrgOwnershipTransferView(APIView):
    """
    POST /api/v1/organizations/me/ownership/transfer/   — owner of the active org
    POST /api/v1/organizations/{pk}/ownership/transfer/ — platform admin

    Body: ``{"membership_id": <int>}`` — an active ``org_admin`` of the org.
    The previous owner stays as ``org_admin`` (ADR-021).
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(request=OwnershipTransferRequestSerializer,
                   responses=OwnershipTransferResponseSerializer)
    def post(self, request, pk=None):
        from apps.core.permissions import get_admin_org
        from .membership import transfer_ownership
        if pk is not None:
            if request.user.role != 'admin':
                raise PermissionDenied()
            if refused := _platform_refusal(request.user, 'ops_admin'):     # QA-BE-024: admin.orgs.write, was any admin
                return refused
            try:
                org = Organization.objects.get(pk=pk)
            except Organization.DoesNotExist:
                raise NotFound('Organization not found.')
        else:
            org = get_admin_org(request.user)
            if org is None:
                raise PermissionDenied('Only the organization owner can transfer ownership.')

        raw_id = request.data.get('membership_id')
        try:
            membership_id = int(raw_id)
        except (TypeError, ValueError):
            return Response({'detail': 'membership_id must be an integer.'},
                            status=status.HTTP_400_BAD_REQUEST)

        owner = transfer_ownership(request.user, org, membership_id, request=request)
        return Response({
            'organization_id': str(org.pk),
            'owner': _member_payload(owner),
        })
