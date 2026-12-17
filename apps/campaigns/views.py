from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.core.errors import ApiError
from apps.core.scope import selector_given

from . import openapi as API
from .models import Campaign
from .serializers import CampaignSerializer


def campaign_org(user):
    """
    FBG-171: the organization whose campaigns the caller manages (``campaigns.manage``: owner or org
    admin by membership in the organization the request names, or a legacy developer's own);
    everyone else gets a coded 403.
    """
    from apps.core.scope import ADMINS, org_role
    org, role = org_role(user)
    if org is None or role not in ADMINS:
        raise ApiError('Only organization owners and admins can manage campaigns.', 'campaigns.forbidden', 403)
    return org


def _state_error(message: str, code: str):
    """A refused change or bad schedule: 400 as before, now with a stable code (FBG-171)."""
    return ApiError(message, code, 400)


class CampaignViewSet(ModelViewSet):
    """
    Org-scoped campaign management (SCR-ORG-096…098): owners and org admins of the
    organization the request names.
    """
    serializer_class   = CampaignSerializer
    permission_classes = [IsAuthenticated]
    http_method_names  = ['get', 'post', 'patch', 'delete', 'head', 'options']

    @API.campaign_list
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):     # schema generation (T-1091)
            return Campaign.objects.none()
        org = campaign_org(self.request.user)
        qs = Campaign.objects.filter(organization=org).select_related('created_by')
        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    def perform_create(self, serializer):
        org = campaign_org(self.request.user)
        serializer.save(organization=org, created_by=self.request.user, status=Campaign.Status.DRAFT)

    def perform_update(self, serializer):
        campaign = self.get_object()
        if campaign.status not in (Campaign.Status.DRAFT, Campaign.Status.SCHEDULED):
            raise _state_error('Only draft or scheduled campaigns can be edited.', 'campaigns.not_editable')
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        campaign = self.get_object()
        if campaign.status not in (Campaign.Status.DRAFT, Campaign.Status.CANCELLED):
            raise _state_error('Only draft or cancelled campaigns can be deleted.', 'campaigns.not_deletable')
        return super().destroy(request, *args, **kwargs)

    @API.send
    @action(detail=True, methods=['post'], url_path='send')
    def send(self, request, pk=None):
        """POST /campaigns/{id}/send/ — queue the campaign for immediate delivery."""
        # select_for_update() prevents concurrent requests from both passing
        # the status check before either writes SENDING (TOCTOU double-send).
        # Celery dispatch is outside the transaction so the commit lands first.
        org = campaign_org(request.user)
        with transaction.atomic():
            try:
                campaign = Campaign.objects.select_for_update().get(pk=pk, organization=org)
            except Campaign.DoesNotExist:
                return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

            if campaign.status not in (Campaign.Status.DRAFT, Campaign.Status.SCHEDULED):
                raise _state_error(f"Cannot send a campaign with status '{campaign.status}'.",
                                   'campaigns.not_sendable')
            from apps.whatsapp.client import OrgWhatsAppNotConfigured, org_can_send
            if not org_can_send(org):       # own number only: never the platform's
                raise ApiError(OrgWhatsAppNotConfigured.message, OrgWhatsAppNotConfigured.code, 409)
            campaign.status = Campaign.Status.SENDING
            campaign.scheduled_at = None
            campaign.save(update_fields=['status', 'scheduled_at', 'updated_at'])   # QA-BE-043 heartbeat

        from .tasks import dispatch_campaign_to_recipients
        dispatch_campaign_to_recipients.delay(str(campaign.id))

        return Response({"detail": "Campaign queued for delivery.", "id": str(campaign.id)})

    @API.cancel
    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        """POST /campaigns/{id}/cancel/ — cancel a scheduled campaign."""
        campaign = self.get_object()
        # QA-BE-033: conditional, so a cancel that loses to the scheduled dispatch says so instead of
        # reporting "cancelled" for a campaign that is already going out.
        if not Campaign.objects.filter(pk=campaign.pk, status=Campaign.Status.SCHEDULED).update(
                status=Campaign.Status.CANCELLED):
            raise _state_error('Only scheduled campaigns can be cancelled.', 'campaigns.not_cancellable')
        campaign.status = Campaign.Status.CANCELLED
        return Response({"detail": "Campaign cancelled.", "id": str(campaign.id)})

    @API.schedule
    @action(detail=True, methods=['post'], url_path='schedule')
    def schedule(self, request, pk=None):
        """POST /campaigns/{id}/schedule/ — set scheduled_at and mark as scheduled."""
        campaign = self.get_object()
        if campaign.status != Campaign.Status.DRAFT:
            raise _state_error('Only draft campaigns can be scheduled.', 'campaigns.not_schedulable')
        scheduled_at = request.data.get('scheduled_at')
        if not scheduled_at:
            raise _state_error('scheduled_at is required.', 'campaigns.schedule_required')
        from apps.core.dates import parse_datetime
        from django.utils import timezone
        dt = parse_datetime(scheduled_at)
        if not dt:
            raise _state_error('Invalid scheduled_at format. Use ISO 8601.', 'campaigns.schedule_invalid')
        if dt <= timezone.now():
            raise _state_error('scheduled_at must be in the future.', 'campaigns.schedule_past')
        campaign.scheduled_at = dt
        campaign.status = Campaign.Status.SCHEDULED
        campaign.save(update_fields=['scheduled_at', 'status'])
        return Response(CampaignSerializer(campaign).data)

    @API.progress
    @action(detail=True, methods=['get'], url_path='progress')
    def progress(self, request, pk=None):
        """GET /campaigns/{id}/progress/ — live send progress."""
        org = campaign_org(request.user)
        if not Campaign.objects.filter(pk=pk, organization=org).exists():
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        from .campaign_manager import CampaignOrchestrator
        snap = CampaignOrchestrator().get_progress(pk)
        return Response(snap)


class CampaignTemplateListView(APIView):
    """GET /campaigns/templates/ — Meta-approved templates of the organization whose campaigns the caller manages."""
    permission_classes = [IsAuthenticated]

    @API.templates
    def get(self, request):
        if request.user.role == 'admin' and not selector_given():   # platform admin outside an org: none
            return Response([], status=status.HTTP_200_OK)
        org = campaign_org(request.user)

        from .campaign_manager import MetaTemplateFetcher
        fetcher   = MetaTemplateFetcher()
        templates = fetcher.list_templates(org)
        data = [
            {
                'name':         t.name,
                'language':     t.language,
                'category':     t.category,
                'body_preview': t.body_preview,
                'components':   t.components,
            }
            for t in templates
        ]
        return Response(data)
