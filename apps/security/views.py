from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import PlatformAudit
from . import openapi as API
from apps.core.audit import SECURITY_LOG, verify
from apps.core.models import AuditEvent
from apps.security.models import ApiSecurityEvent
from apps.security.serializers import ApiSecurityEventSerializer


class SecurityEventListView(ListAPIView):
    """Security events, read from the audit trail (KI-123). An erased person's have no address or details (KI-163)."""
    serializer_class   = ApiSecurityEventSerializer
    permission_classes = [PlatformAudit]

    @API.events
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs         = AuditEvent.objects.filter(source=SECURITY_LOG)
        event_type = self.request.query_params.get('event_type')
        ip         = self.request.query_params.get('ip')
        org_id     = self.request.query_params.get('org_id')
        if event_type:
            qs = qs.filter(action=f'security.{event_type}')
        if ip:
            import ipaddress
            from rest_framework.exceptions import ValidationError
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                raise ValidationError({'ip': 'An IP address.'}) from None
            qs = qs.filter(personal__ip=ApiSecurityEvent._meta.get_field('ip_address').get_prep_value(ip))
        if org_id:
            qs = qs.filter(organization_id=org_id)
        return qs.order_by('-seq')


class ChainVerifyView(APIView):
    permission_classes = [PlatformAudit]

    @API.chain_verify
    def get(self, request):
        from apps.core.query_params import int_param
        limit = int_param(request.query_params, 'limit', 1000, min_value=1, max_value=10_000)
        v = verify(newest=limit)
        message = (f'Chain broken at record {v.broken_at}: {v.reason}' if not v.ok
                   else f'OK — {v.checked} records verified' if v.checked else 'OK — empty log')
        return Response({'valid': v.ok, 'message': message, 'records_checked': v.checked})
