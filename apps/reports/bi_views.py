"""
Enterprise BI analytics views.

Three endpoints that delegate all computation to analytics_engine.py:
  GET /reports/funnel/       — 6-stage sales funnel + conversion rates
  GET /reports/wa-tokens/    — last 6 months WA AI token usage
  GET /reports/leaderboard/  — agent speed leaderboard (Redis sorted set)
"""
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import openapi as API
from apps.core.scope import IsOrgReportReader
from apps.core.permissions import IsAdminOrOrgAdmin, get_user_org
from .analytics_engine import (
    compute_funnel,
    compute_wa_token_usage,
    get_agent_speed_leaderboard,
    refresh_leaderboard,
)


def _org_or_403(request):
    """Return (org, None) or (None, 403 Response)."""
    from rest_framework import status as drf_status

    if request.user.role == 'admin':
        org_id = request.query_params.get('org')
        if not org_id:
            return None, Response(
                {'detail': 'admin must supply ?org=<uuid>'},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        from apps.organizations.models import Organization
        try:
            import uuid
            return Organization.objects.get(id=uuid.UUID(org_id)), None
        except (Organization.DoesNotExist, ValueError):
            return None, Response(
                {'detail': 'Organization not found.'},
                status=drf_status.HTTP_404_NOT_FOUND,
            )

    from apps.core.scope import report_org
    org = report_org(request.user)                     # FBG-009: report readers of the active org
    if org is None:
        return None, Response(
            {'detail': 'No organization found for this user.'},
            status=drf_status.HTTP_403_FORBIDDEN,
        )
    return org, None


class FunnelAnalyticsView(APIView):
    """GET /reports/funnel/ — 6-stage sales funnel conversion rates."""
    permission_classes = [IsOrgReportReader]

    @API.funnel
    def get(self, request):
        org, err = _org_or_403(request)
        if err:
            return err
        from rest_framework import exceptions

        from . import performance as P
        from .analytics_engine import compute_funnel_steps
        try:                                                            # FBG-137: steps over a period
            p = P.period(org, request.query_params.get('from'), request.query_params.get('to'))
        except P.PeriodInvalid as exc:
            raise exceptions.ValidationError({'period': str(exc)}) from None
        return Response({**compute_funnel(org), 'period': compute_funnel_steps(org, p)})


class WaTokenUsageView(APIView):
    """GET /reports/wa-tokens/ — rolling 6-month WhatsApp AI token usage."""
    permission_classes = [IsOrgReportReader]

    @API.wa_tokens
    def get(self, request):
        org, err = _org_or_403(request)
        if err:
            return err
        return Response(compute_wa_token_usage(org))


class AgentSpeedLeaderboardView(APIView):
    """GET /reports/leaderboard/ — top agents ranked by response speed."""
    permission_classes = [IsOrgReportReader]

    @API.speed_leaderboard
    def get(self, request):
        org, err = _org_or_403(request)
        if err:
            return err
        from apps.core.query_params import int_param
        top_n = int_param(request.query_params, 'top_n', 10, min_value=1, max_value=50)

        q = request.query_params
        if q.get('from') or q.get('to'):                                # FBG-135: a chosen period
            from rest_framework import exceptions

            from . import performance as P
            from .analytics_engine import leaderboard_for_period
            try:
                p = P.period(org, q.get('from'), q.get('to'))
            except P.PeriodInvalid as exc:
                raise exceptions.ValidationError({'period': str(exc)}) from None
            return Response(leaderboard_for_period(org, p.start, p.end, top_n))

        refresh = q.get('refresh') == '1'
        if refresh:
            refresh_leaderboard(org)

        return Response(get_agent_speed_leaderboard(org, top_n))
