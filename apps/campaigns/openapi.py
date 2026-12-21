"""
OpenAPI descriptions of the campaign and public referral endpoints (T-1091, KI-037).

Plain ``APIView``s answering with hand-built dicts or redirects; these describe
them for the schema only. Keep them in step with ``views.py`` and ``public_views.py``.
"""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

from .serializers import CampaignSerializer

ERROR = OpenApiResponse(description='Refused; `detail` and `error_info` (ADR-017)')

templates = extend_schema(responses={200: inline_serializer('CampaignTemplate', {
    'name': s.CharField(), 'language': s.CharField(), 'category': s.CharField(),
    'body_preview': s.CharField(allow_blank=True), 'components': s.JSONField()}, many=True), 403: ERROR},
    description='Meta-approved WhatsApp templates for the caller\'s organization; empty without one.')
platform_stats = extend_schema(auth=[], responses=inline_serializer('PublicPlatformStats', {
    'total_verifications': s.IntegerField(), 'scams_caught': s.IntegerField(), 'active_orgs': s.IntegerField(),
    'leads_generated_today': s.IntegerField()}), description='Anonymous aggregate counts, cached for 60 seconds.')
CONVERTED = inline_serializer('ReferralConverted', {'org_whatsapp_number': s.CharField(allow_blank=True),
                                                    'org_slug': s.CharField()})
referral_convert = extend_schema(
    auth=[],
    request=inline_serializer('ReferralConvertRequest', {
        'ref': s.CharField(max_length=40), 'phone': s.CharField(help_text='E.164, e.g. +923001234567'),
        'source': s.CharField(required=False, default='web', max_length=20)}),
    responses={201: CONVERTED, 200: OpenApiResponse(CONVERTED, description='No lead could be created'),
               400: ERROR, 404: ERROR, 429: ERROR},
    description='Creates a lead in the referring organization and returns its WhatsApp number.')
verify_redirect = extend_schema(
    auth=[], parameters=[OpenApiParameter('ref', str)],
    responses={302: OpenApiResponse(description='To the public verify page (with `org` and `ref` when the code '
                                                'is valid)')},
    description='Counts the click on a referral link.')

# ── Campaign viewset (FBG-171): owners and org admins of the organization the request names ──
FORBIDDEN = OpenApiResponse(description='403 `campaigns.forbidden`: not an owner or org admin of the organization')
REFUSED = OpenApiResponse(description='400 with a code: `campaigns.not_sendable`, `not_cancellable`, '
                                      '`not_schedulable`, `schedule_required`, `schedule_invalid`, `schedule_past`')
QUEUED = inline_serializer('CampaignQueued', {'detail': s.CharField(), 'id': s.UUIDField()})
PROGRESS = inline_serializer('CampaignProgress', {
    'total': s.IntegerField(), 'sent': s.IntegerField(), 'failed': s.IntegerField(), 'pending': s.IntegerField(),
    'pct_complete': s.FloatField(help_text='Sent and failed as a share of the recipients, 0–100')})
STATUS_PARAM = OpenApiParameter('status', str, enum=['draft', 'scheduled', 'sending', 'sent', 'cancelled', 'failed'],
                                description='Only campaigns in this status')

campaign_list = extend_schema(parameters=[STATUS_PARAM],
                              description='The organization\'s campaigns, newest first, 20 a page. 403 `campaigns.forbidden` for '
                                          'anyone but its owners and org admins.')
send = extend_schema(request=None, responses={200: QUEUED, 400: REFUSED, 403: FORBIDDEN, 404: ERROR,
                                              409: OpenApiResponse(description='`whatsapp.not_configured`: the '
                                                                   'organization has no WhatsApp number of its own')},
                     description='Queue a draft or scheduled campaign for delivery now, from the organization\'s own '
                                 'number. Recipients: leads that may be contacted, without those who sent STOP.')
cancel = extend_schema(request=None, responses={200: QUEUED, 400: REFUSED, 403: FORBIDDEN, 404: ERROR},
                       description='Cancel a scheduled campaign.')
schedule = extend_schema(
    request=inline_serializer('CampaignSchedule', {'scheduled_at': s.DateTimeField()}),
    responses={200: CampaignSerializer, 400: REFUSED, 403: FORBIDDEN, 404: ERROR},
    description='Schedule a draft campaign for a future time (ISO 8601 with offset).')
progress = extend_schema(responses={200: PROGRESS, 403: FORBIDDEN, 404: ERROR},
                         description='Delivery counts so far.')
