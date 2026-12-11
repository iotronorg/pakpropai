"""
OpenAPI descriptions of the lead admin endpoints (T-1091, KI-037).

Plain ``APIView``s answering with hand-built dicts; these describe them for the
schema only. Keep them in step with ``admin_views.py``.
"""
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description='Refused; `detail` and `error_info` (ADR-017)')

bulk_assign = extend_schema(
    request=inline_serializer('BulkAssignLeadsRequest', {
        'lead_ids': s.ListField(child=s.UUIDField(), max_length=200), 'agent_id': s.IntegerField()}),
    responses={200: inline_serializer('BulkAssignLeadsResult', {
        'assigned': s.IntegerField(help_text='Leads newly assigned (already-assigned ones are skipped)'),
        'agent_id': s.IntegerField()}), 400: ERROR, 403: ERROR, 404: ERROR, 429: ERROR},
    description='Admins and organization owners; an owner\'s agent must work for the organization.')
duplicates = extend_schema(responses={200: inline_serializer('DuplicateLeadGroups', {
    'count': s.IntegerField(), 'results': inline_serializer('DuplicateLeadGroup', {
        'normalized_phone': s.CharField(), 'leads': inline_serializer('DuplicateLead', {
            'id': s.UUIDField(), 'phone': s.CharField(), 'status': s.CharField(), 'intent': s.CharField(),
            'created_at': s.DateTimeField(),
            'organization_id': s.UUIDField(allow_null=True, help_text='null: no organization (FBG-134)')},
            many=True)}, many=True)}), 403: ERROR},
    description='Platform admins who may read organizations (super, ops, compliance, billing, support): '
                'leads whose phone numbers normalize to the same value. FBG-161: owners, org admins, team '
                'managers and CRM operators of the active organization (`X-Organization-ID`) get that '
                'organization\'s leads only, without leads whose contact is withheld.')
merge = extend_schema(
    request=inline_serializer('MergeLeadsRequest', {'primary_id': s.UUIDField(), 'secondary_id': s.UUIDField()}),
    responses={200: inline_serializer('MergeLeadsResult', {
        'detail': s.CharField(), 'primary_id': s.UUIDField(), 'messages_transferred': s.IntegerField(),
        'transferred': s.DictField(child=s.IntegerField(), help_text='FBG-162: what moved → count: messages, '
                                  'enquiries, visits, tasks, offers, activities, saved_listings, …; '
                                  '`offers_withdrawn`: accepted offers withdrawn (see the description)')}),
        400: ERROR, 403: ERROR, 404: ERROR,
        409: OpenApiResponse(description='`lead.merge_other_org`: the leads belong to different organizations')},
    description='Super and ops admins (FBG-134). Both leads must belong to the same organization. Everything on '
                'the secondary (messages, enquiries, visits, tasks, offers, team notes and history, kept '
                'listings, …) moves to the primary, then the secondary is deleted; audited as `lead.merged` '
                'with the counts (FBG-162). A listing kept on both stays once. Where both leads have an accepted '
                'offer on the same listing, the primary\'s stands and the other becomes `withdrawn`. FBG-161: '
                'owners, org admins, team managers and CRM operators merge two leads of the active '
                'organization (404 for any other lead).')
