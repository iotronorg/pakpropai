import csv
import hashlib
import io
import logging
from datetime import timedelta

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView
from rest_framework.response import Response

from apps.core.permissions import PlatformCompliance, IsAdminOrOrgAdmin, get_admin_org

from . import openapi as API
from .models import (
    DataExportFile, DataExportRequest, DataDeletionRequest,
    PIIDetectionEvent, PrivacyAuditLog,
    ComplianceSanctionRecord, SanctionScreeningResult,
)

logger = logging.getLogger(__name__)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class ConsentView(APIView):
    """
    The person's own consent per purpose, in every market (FBG-083). Marketing, analytics and AI
    processing take effect at once (``apps.compliance.consent``); AI memory has its own endpoint,
    which also deletes the profile (T-2040).
    """
    permission_classes = [IsAuthenticated]

    @API.consent_list
    def get(self, request):
        from . import consent
        return Response({'results': consent.states(request.user)})

    @API.consent
    def post(self, request):
        from . import consent
        purpose = request.data.get('purpose')
        revoke = str(request.data.get('revoke', False)).lower() in ('true', '1', 'yes')
        valid = [p.value for p in consent.EDITABLE]
        if purpose not in valid:
            return Response({'detail': f"Invalid purpose. Choose from: {valid}"},
                            status=status.HTTP_400_BAD_REQUEST)
        record = consent.set_choice(request.user, purpose, not revoke)
        return Response({'purpose': purpose, 'is_active': record.is_active})


class DataExportView(APIView):
    """
    Export one's own data. Open to every signed-in person in every market (KI-085,
    owner decision 2026-11-25). A request still being prepared is returned instead of
    starting another, so repeated clicks queue one export.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        return self._request_export(request)

    @API.export_list
    def get(self, request):
        """The caller's own exports, newest first (FBG-084). Asking for one is POST only."""
        rows = list(DataExportRequest.objects.filter(user=request.user).order_by('-requested_at')[:20])
        expiry = dict(DataExportFile.objects.filter(request__in=rows).values_list('request_id', 'expires_at'))
        return Response({'results': [
            {'id': str(r.pk), 'status': r.status, 'requested_at': r.requested_at,
             'completed_at': r.completed_at, 'expires_at': expiry.get(r.pk)} for r in rows]})

    def _request_export(self, request):
        from django.db import transaction
        from .tasks import generate_data_export
        S = DataExportRequest.Status
        with transaction.atomic():
            type(request.user).objects.select_for_update().filter(pk=request.user.pk).first()
            open_req = DataExportRequest.objects.filter(
                user=request.user, status__in=[S.PENDING, S.PROCESSING],
                requested_at__gt=timezone.now() - timedelta(hours=1)).order_by('-requested_at').first()
            if open_req is not None:
                return Response({'id': str(open_req.id), 'status': open_req.status}, status=status.HTTP_200_OK)
            req = DataExportRequest.objects.create(user=request.user)
            req_id = str(req.id)
            transaction.on_commit(lambda: generate_data_export.delay(req_id))
        return Response({'id': req_id, 'status': req.status}, status=status.HTTP_202_ACCEPTED)


class DataExportStatusView(APIView):
    """State of one's own export."""
    permission_classes = [IsAuthenticated]

    @API.export_status
    def get(self, request, request_id):
        req = get_object_or_404(DataExportRequest, pk=request_id, user=request.user)
        f = DataExportFile.objects.filter(request=req).only('expires_at').first()
        return Response({'id': str(req.pk), 'status': req.status, 'requested_at': req.requested_at,
                         'expires_at': f.expires_at if f else None})


class DataExportDownloadView(APIView):
    """The file, for the person it is about only."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={(200, 'application/json'): OpenApiTypes.BINARY})
    def get(self, request, request_id):
        f = get_object_or_404(DataExportFile, request_id=request_id, request__user=request.user,
                              expires_at__gt=timezone.now())
        logger.info('data_export.downloaded request=%s', request_id)
        return HttpResponse(f.payload, content_type='application/json', headers={
            'Content-Disposition': f'attachment; filename="realtron-data-{request_id}.json"',
            'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


class DataDeletionView(APIView):
    """
    Delete one's own account and data. Open to every signed-in person in every
    market (KI-112, owner decision 2026-11-30), like export (KI-085). A request
    still open is returned instead of queuing a second erasure.
    """
    permission_classes = [IsAuthenticated]

    @API.deletion
    def delete(self, request):
        from django.db import transaction
        from .erasure import blocked_code, blocked_reason
        from .tasks import execute_data_deletion
        if reason := blocked_reason(request.user):
            return Response({'detail': reason, 'code': blocked_code(reason),
                             'error_info': {'status': 409, 'code': blocked_code(reason), 'message': reason}},
                            status=status.HTTP_409_CONFLICT)
        S = DataDeletionRequest.Status
        with transaction.atomic():
            type(request.user).objects.select_for_update().filter(pk=request.user.pk).first()
            open_req = (DataDeletionRequest.objects.filter(user=request.user, status__in=[S.PENDING, S.PROCESSING])
                        .order_by('-requested_at').first())
            if open_req is not None:
                return self._signed_out({'id': str(open_req.id), 'status': open_req.status}, status.HTTP_200_OK)
            req = DataDeletionRequest.objects.create(user=request.user, request_source='api')
            req_id = str(req.id)
            transaction.on_commit(lambda: execute_data_deletion.delay(req_id))
        return self._signed_out({'id': req_id, 'status': req.status}, status.HTTP_202_ACCEPTED)

    @staticmethod
    def _signed_out(body, code):
        """FBG-085: without the cookies, another account can sign in on this browser at once."""
        from apps.users.views import _clear_auth_cookies
        response = Response(body, status=code)
        _clear_auth_cookies(response)
        return response


# ── Privacy compliance views ────────────────────────────────────────────────

def _org_rows(request, qs):
    """
    The rows the caller may read (FBG-082): a platform admin all of them (``?org=`` narrows), anyone
    else only those of the organization they administer. No organization → nothing, whatever the
    account type (filtering only ``developer`` accounts let the others read every organization).
    """
    if request.user.role == 'admin':
        org_id = request.query_params.get('org')
        if org_id:
            import uuid
            from rest_framework.exceptions import ValidationError
            try:
                return qs.filter(org_id=uuid.UUID(org_id))
            except ValueError:
                raise ValidationError({'org': 'Must be an organization id.'}) from None
        return qs
    org = get_admin_org(request.user)
    return qs.filter(org=org) if org is not None else qs.none()


class PrivacyAuditLogView(APIView):
    permission_classes = [IsAdminOrOrgAdmin]

    @API.privacy_log
    def get(self, request):
        qs = _org_rows(request, PrivacyAuditLog.objects.order_by('-created_at'))

        action = request.query_params.get('action')
        if action:
            qs = qs.filter(action=action)
        jurisdiction = request.query_params.get('jurisdiction')
        if jurisdiction:
            qs = qs.filter(jurisdiction=jurisdiction)

        data = list(qs.values(
            'id', 'action', 'actor_id', 'subject_identifier',
            'jurisdiction', 'regulation', 'details', 'is_sensitive', 'created_at',
        )[:200])
        return Response(data)


class RightToBeForgottenView(APIView):
    permission_classes = [IsAdminOrOrgAdmin]

    @API.rtbf
    def post(self, request):
        import re
        phone = request.data.get('phone_e164', '').strip()
        reason = request.data.get('reason', '')

        if not re.match(r'^\+\d{7,15}$', phone):
            return Response({'detail': 'Invalid E.164 phone number.'}, status=status.HTTP_400_BAD_REQUEST)

        org = get_admin_org(request.user)
        if request.user.role != 'admin' and org is None:
            return Response({'detail': 'No organization found.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            from apps.compliance.erasure import RTBFOrchestrator
            req = RTBFOrchestrator().initiate(phone, org, requested_by_user=request.user)
        except ValueError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        from apps.compliance.tasks import execute_rtbf_erasure
        execute_rtbf_erasure.delay(str(req.id))

        return Response({'request_id': str(req.id)}, status=status.HTTP_202_ACCEPTED)


class RTBFStatusView(APIView):
    permission_classes = [IsAdminOrOrgAdmin]

    @API.rtbf_status
    def get(self, request, request_id):
        try:
            req = DataDeletionRequest.objects.get(id=request_id)
        except DataDeletionRequest.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        if request.user.role != 'admin':
            org = get_admin_org(request.user)
            from apps.core.permissions import _membership_role_by_id
            # Legacy rule kept: only the subject org's owner (ADR-020: via membership).
            if org is None or _membership_role_by_id(req.user, org.pk) != 'owner':
                return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)

        return Response({
            'id': str(req.id),
            'status': req.status,
            'regulation': req.regulation,
            'request_source': req.request_source,
            'requested_at': req.requested_at,
            'completed_at': req.completed_at,
            'erasure_scope': req.erasure_scope,
        })


class PrivacyAuditExportView(APIView):
    permission_classes = [IsAdminOrOrgAdmin]

    @API.privacy_export
    def get(self, request):
        qs = _org_rows(request, PrivacyAuditLog.objects.order_by('-created_at'))

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(['id', 'action', 'subject_identifier', 'jurisdiction',
                         'regulation', 'is_sensitive', 'created_at'])
        for row in qs.values_list('id', 'action', 'subject_identifier',
                                   'jurisdiction', 'regulation', 'is_sensitive', 'created_at'):
            writer.writerow(row)

        response = HttpResponse(buf.getvalue(), content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="privacy_audit.csv"'
        return response


class PIIDetectionSummaryView(APIView):
    permission_classes = [IsAdminOrOrgAdmin]

    @API.pii_summary
    def get(self, request):
        from django.db.models import Count
        from django.utils import timezone as tz
        from datetime import timedelta

        cutoff = tz.now() - timedelta(hours=24)
        qs = _org_rows(request, PIIDetectionEvent.objects.filter(detected_at__gte=cutoff))


        summary = dict(qs.values_list('pattern_name').annotate(count=Count('id')).values_list('pattern_name', 'count'))
        return Response(summary)


# ── AML / Sanction compliance views ─────────────────────────────────────────

class ComplianceScreeningListView(APIView):
    """GET /compliance/screenings/ — list screening results scoped to org."""
    permission_classes = [IsAdminOrOrgAdmin]

    @API.screenings
    def get(self, request):
        qs = _org_rows(request, SanctionScreeningResult.objects.order_by('-screened_at'))

        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)

        date_from = request.query_params.get('date_from')
        if date_from:
            qs = qs.filter(screened_at__date__gte=date_from)

        data = list(qs.values(
            'screening_id', 'screened_name', 'id_number_prefix',
            'list_source', 'match_type', 'risk_score',
            'deal_lock_id', 'org_id', 'status', 'screened_at',
        )[:200])
        return Response(data)


class ComplianceScreeningDetailView(APIView):
    """GET /compliance/screenings/<uuid:screening_id>/ — single result."""
    permission_classes = [IsAdminOrOrgAdmin]

    @API.screening
    def get(self, request, screening_id):
        sr = _org_rows(request, SanctionScreeningResult.objects.all()).filter(screening_id=screening_id).first()
        if sr is None:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            'screening_id':     str(sr.screening_id),
            'screened_name':    sr.screened_name,
            'id_number_prefix': sr.id_number_prefix,
            'list_source':      sr.list_source,
            'match_type':       sr.match_type,
            'risk_score':       sr.risk_score,
            'deal_lock_id':     str(sr.deal_lock_id) if sr.deal_lock_id else None,
            'org_id':           str(sr.org_id) if sr.org_id else None,
            'status':           sr.status,
            'screened_at':      sr.screened_at,
        })


class ComplianceSanctionListView(APIView):
    """GET /compliance/sanctions/ — admin only list; POST — admin only create."""
    permission_classes = [PlatformCompliance]

    @API.sanctions
    def get(self, request):
        qs = ComplianceSanctionRecord.objects.filter(is_active=True).order_by('-created_at')
        data = list(qs.values(
            'id', 'name', 'id_number_prefix', 'id_type',
            'list_source', 'risk_level', 'org_id', 'is_active', 'created_at',
        )[:500])
        return Response(data)

    @API.sanction_add
    def post(self, request):
        import hashlib as _hl
        name       = (request.data.get('name') or '').strip()
        id_number  = (request.data.get('id_number') or '').strip()
        id_type    = request.data.get('id_type', '')
        list_source = request.data.get('list_source', 'LOCAL')
        risk_level = request.data.get('risk_level', 'high')

        if not name:
            return Response({'detail': 'name is required.'}, status=status.HTTP_400_BAD_REQUEST)

        prefix   = id_number[:4] if id_number else ''
        id_hash  = _hl.sha256(id_number.encode()).hexdigest() if id_number else ''

        record = ComplianceSanctionRecord.objects.create(
            name=name,
            id_number_prefix=prefix,
            id_number_hash=id_hash,
            id_type=id_type,
            list_source=list_source,
            risk_level=risk_level,
            added_by=request.user,
        )
        return Response({'id': str(record.id)}, status=status.HTTP_201_CREATED)


class ComplianceSanctionDetailView(APIView):
    """PATCH/DELETE /compliance/sanctions/<id>/ — admin only."""
    permission_classes = [PlatformCompliance]

    @API.sanction_update
    def patch(self, request, record_id):
        try:
            rec = ComplianceSanctionRecord.objects.get(id=record_id)
        except ComplianceSanctionRecord.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        for field in ('name', 'list_source', 'risk_level', 'id_type'):
            if field in request.data:
                setattr(rec, field, request.data[field])
        rec.save()
        return Response({'id': str(rec.id), 'is_active': rec.is_active})

    @API.sanction_delete
    def delete(self, request, record_id):
        try:
            rec = ComplianceSanctionRecord.objects.get(id=record_id)
        except ComplianceSanctionRecord.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        rec.is_active = False
        rec.save(update_fields=['is_active'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class ComplianceReportExportView(APIView):
    """GET /compliance/export/ — org-scoped CSV of screening results."""
    permission_classes = [IsAdminOrOrgAdmin]

    @API.screenings_export
    def get(self, request):
        qs = _org_rows(request, SanctionScreeningResult.objects.order_by('-screened_at'))

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            'screening_id', 'screened_name', 'id_number_prefix',
            'list_source', 'match_type', 'risk_score', 'status', 'screened_at',
        ])
        for row in qs.values_list(
            'screening_id', 'screened_name', 'id_number_prefix',
            'list_source', 'match_type', 'risk_score', 'status', 'screened_at',
        ):
            writer.writerow(row)

        response = HttpResponse(buf.getvalue(), content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="compliance_screenings.csv"'
        return response
