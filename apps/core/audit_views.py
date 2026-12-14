"""
Reading the unified audit trail (T-3070, ADR-060).

    GET /api/v1/audit-events/?category&kind&action&actor&organization&target_type&target_id&from&to&limit&offset
    GET /api/v1/audit-events/verify/        (platform admins)

Super, operations and compliance admins (admin.audit) see every event. The owner and admins of an organization see
that organization's events, without security events and without addresses or
browser strings.

``kind``, ``actor_phone`` and an ``actor`` given as a phone number came from the older ``audit-log/`` (KI-123),
so the console needs only this trail.
"""
import re
import uuid
from apps.core.permissions import PlatformAudit
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_tz

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import exceptions
from rest_framework import serializers as s
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import CATEGORIES

_ORG_ROLES = ('owner', 'org_admin')
_HIDDEN_FOR_ORGS = ('ip', 'user_agent')
KINDS = ('create', 'update', 'delete', 'login', 'logout', 'approve', 'reject', 'ban', 'config')   # AuditLog.Action
_PHONE = re.compile(r'^\+?[0-9]{3,15}$')


# Response shapes, for the OpenAPI schema only (FBG-121).
AUDIT_PAGE = inline_serializer('AuditEventPage', {
    'count': s.IntegerField(), 'limit': s.IntegerField(), 'offset': s.IntegerField(),
    'results': inline_serializer('AuditEvent', {
        'seq': s.IntegerField(), 'at': s.DateTimeField(), 'category': s.ChoiceField(choices=list(CATEGORIES)),
        'action': s.CharField(), 'actor_id': s.CharField(allow_null=True),
        'actor_phone': s.CharField(allow_null=True, help_text='Platform admins only; null for organizations'),
        'organization_id': s.CharField(allow_null=True), 'target_type': s.CharField(), 'target_id': s.CharField(),
        'meta': s.DictField(help_text='No personal data'),
        'details': s.DictField(help_text='Personal part (detail, before, after; ip and user_agent for platform '
                                         'admins only); empty once redacted'),
        'redacted': s.BooleanField(), 'hash': s.CharField()}, many=True)})
AUDIT_VERDICT = inline_serializer('AuditChainVerdict', {
    'ok': s.BooleanField(), 'checked': s.IntegerField(), 'head_seq': s.IntegerField(allow_null=True),
    'head_hash': s.CharField(), 'broken_at': s.IntegerField(allow_null=True), 'reason': s.CharField()})


def _day(value, name):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise exceptions.ValidationError({name: 'YYYY-MM-DD.'}) from None


def _actor_phones(events) -> dict:
    from apps.users.models import User
    ids = set()
    for e in events:
        try:
            ids.add(uuid.UUID(e.actor_id))
        except ValueError:
            continue
    return {str(pk): phone for pk, phone in User.objects.filter(pk__in=ids).values_list('pk', 'phone')}


class AuditEventListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[OpenApiParameter('category', str, enum=list(CATEGORIES)), OpenApiParameter('action', str),
                    OpenApiParameter('kind', str, enum=list(KINDS), description='Kind of admin action'),
                    OpenApiParameter('actor', str, description='User id; platform admins: or part of a phone number '
                                                               '(digits, at least 3)'), OpenApiParameter('organization', str, description='Admins only'),
                    OpenApiParameter('target_type', str), OpenApiParameter('target_id', str),
                    OpenApiParameter('from', str, description='First UTC day'),
                    OpenApiParameter('to', str, description='Last UTC day'),
                    OpenApiParameter('limit', int), OpenApiParameter('offset', int)],
        description='Events, newest first',
        responses={200: AUDIT_PAGE,
                   403: OpenApiResponse(description='Not an admin of the platform or the organization')})
    def get(self, request):
        from .models import AuditEvent
        from .permissions import active_org_role, get_user_org, is_platform_role
        from .query_params import limit_offset
        user, q = request.user, request.query_params
        qs = AuditEvent.objects.all()
        platform = user.role == 'admin'
        if platform:
            if not is_platform_role(user, 'ops_admin', 'compliance_admin'):          # KI-158: as PlatformAudit
                raise exceptions.PermissionDenied('Your platform role does not include the audit trail.')
            if q.get('organization'):
                qs = qs.filter(organization_id=q['organization'][:64])
        else:
            org = get_user_org(user)
            if org is None or active_org_role(user) not in _ORG_ROLES:
                raise exceptions.PermissionDenied("Only the organization's owner and admins see its audit trail.")
            qs = qs.filter(organization_id=str(org.pk)).exclude(category='security')
        if (category := q.get('category')):
            if category not in CATEGORIES:
                raise exceptions.ValidationError({'category': f'One of {", ".join(CATEGORIES)}.'})
            qs = qs.filter(category=category)
        if (kind := q.get('kind')):
            if kind not in KINDS:
                raise exceptions.ValidationError({'kind': f'One of {", ".join(KINDS)}.'})
            qs = qs.filter(meta__kind=kind)
        if (actor := q.get('actor', '').strip()[:100]):
            if platform and _PHONE.match(actor):
                from apps.users.models import User
                ids = User.objects.filter(phone__contains=actor).values_list('pk', flat=True)
                qs = qs.filter(actor_id__in=[str(pk) for pk in ids])
            else:
                qs = qs.filter(actor_id=actor)
        for param, column in (('action', 'action'), ('target_type', 'target_type__iexact'),
                              ('target_id', 'target_id')):
            if (value := q.get(param)):
                qs = qs.filter(**{column: value[:100]})
        if q.get('from'):
            qs = qs.filter(at__gte=datetime.combine(_day(q['from'], 'from'), time.min, tzinfo=dt_tz.utc))
        if q.get('to'):
            qs = qs.filter(at__lt=datetime.combine(_day(q['to'], 'to') + timedelta(days=1), time.min,
                                                   tzinfo=dt_tz.utc))
        limit, offset = limit_offset(q, default=50, maximum=200)
        total = qs.count()
        events = list(qs.order_by('-seq')[offset:offset + limit])
        phones = _actor_phones(events) if platform else {}
        rows = []
        for e in events:
            personal = dict(e.personal or {})
            if not platform:
                for key in _HIDDEN_FOR_ORGS:
                    personal.pop(key, None)
            rows.append({'seq': e.seq, 'at': e.at, 'category': e.category, 'action': e.action,
                         'actor_id': e.actor_id or None, 'actor_phone': phones.get(e.actor_id),
                         'organization_id': e.organization_id or None,
                         'target_type': e.target_type, 'target_id': e.target_id, 'meta': e.meta,
                         'details': personal, 'redacted': e.redacted_at is not None, 'hash': e.record_hash})
        return Response({'count': total, 'limit': limit, 'offset': offset, 'results': rows})


class AuditChainVerifyView(APIView):
    permission_classes = [PlatformAudit]

    @extend_schema(responses={200: AUDIT_VERDICT}, description='Walks the whole chain; stops at the first broken row.')
    def get(self, request):
        from .audit import verify
        return Response(verify().as_dict())
