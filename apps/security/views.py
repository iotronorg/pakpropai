from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import PlatformAudit
from . import openapi as API
from apps.security.models import ApiSecurityEvent
from apps.security.serializers import ApiSecurityEventSerializer


class SecurityEventListView(ListAPIView):
    serializer_class   = ApiSecurityEventSerializer
    permission_classes = [PlatformAudit]

    @API.events
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs         = ApiSecurityEvent.objects.all()
        event_type = self.request.query_params.get('event_type')
        ip         = self.request.query_params.get('ip')
        org_id     = self.request.query_params.get('org_id')
        if event_type:
            qs = qs.filter(event_type=event_type)
        if ip:
            import ipaddress
            from rest_framework.exceptions import ValidationError
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                raise ValidationError({'ip': 'An IP address.'}) from None
            qs = qs.filter(ip_address=ip)
        if org_id:
            qs = qs.filter(organization_id=org_id)
        return qs.order_by('-created_at')


class ChainVerifyView(APIView):
    permission_classes = [PlatformAudit]

    @API.chain_verify
    def get(self, request):
        from apps.core.query_params import int_param
        limit = int_param(request.query_params, 'limit', 1000, min_value=1, max_value=10_000)
        ok, msg, checked = ApiSecurityEvent.verify_recent(limit=limit)
        return Response({'valid': ok, 'message': msg, 'records_checked': checked})
