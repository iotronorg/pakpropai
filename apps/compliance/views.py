import csv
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

from apps.core.audit import PRIVACY_FACTS, PRIVACY_LOG
from apps.core.models import AuditEvent, AuditLog
from apps.core.permissions import PlatformCompliance, ComplianceOrOrgAdmin, get_admin_org

from . import openapi as API
from .models import (
    DataExportFile, DataExportRequest, DataDeletionRequest,
    PIIDetectionEvent,
    ComplianceSanctionRecord, SanctionScreeningResult,
)

logger = logging.getLogger(__name__)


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

def _org_rows(request, qs, column='org_id'):
    """
    The rows the caller may read (FBG-082): a super or compliance admin all of them (``?org=`` narrows), anyone
    else only those of the organization they administer. No organization → nothing, whatever the
    account type (filtering only ``developer`` accounts let the others read every organization).
    """
    if request.user.role == 'admin':
        org_id = request.query_params.get('org')
        if org_id:
            import uuid
            from rest_framework.exceptions import ValidationError
            try:
                return qs.filter(**{column: str(uuid.UUID(org_id))})
            except ValueError:
                raise ValidationError({'org': 'Must be an organization id.'}) from None
        return qs
    org = get_admin_org(request.user)
    return qs.filter(**{column: str(org.pk)}) if org is not None else qs.none()


def _privacy_rows(request):
    """
    The privacy log rows the caller may read, with the list's filters (the export uses the same, FBG-114).
    Read from the audit trail (KI-123); its other privacy events (opt-outs, exports) are not part of this log.
    """
    qs = _org_rows(request, AuditEvent.objects.filter(source=PRIVACY_LOG).order_by('-seq'), 'organization_id')
    action = request.query_params.get('action')
    if action:
        qs = qs.filter(action=f'privacy.{action}')
    jurisdiction = request.query_params.get('jurisdiction')
    if jurisdiction:
        qs = qs.filter(meta__jurisdiction=jurisdiction)
    return qs


def _privacy_entry(e) -> dict:
    facts = {k: e.meta[k] for k in PRIVACY_FACTS if k in e.meta}
    return {
        'id':                 e.meta['legacy_id'],
        'action':             e.action.removeprefix('privacy.'),
        'actor_id':           e.actor_id or None,
        'subject_identifier': e.target_id,
        'jurisdiction':       e.meta['jurisdiction'],
        'regulation':         e.meta['regulation'],
        'details':            {**facts, **e.personal.get('details', {})},     # facts outlive the actor's erasure
        'is_sensitive':       e.meta['sensitive'],
        'created_at':         e.at,
    }


def _erasures_started():
    """Who started which erasure request, from the trail (KI-123): ``meta.request_id``."""
    return AuditEvent.objects.filter(source=PRIVACY_LOG, action='privacy.erasure_initiated')


def _screening_rows(request):
    """The screening results the caller may read, with the list's filters (the export uses the same, FBG-114)."""
    from datetime import date
    from rest_framework.exceptions import ValidationError
    qs = _org_rows(request, SanctionScreeningResult.objects.order_by('-screened_at'))
    status_filter = request.query_params.get('status')
    if status_filter:
        qs = qs.filter(status=status_filter)
    date_from = request.query_params.get('date_from')
    if date_from:
        try:
            qs = qs.filter(screened_at__date__gte=date.fromisoformat(date_from))
        except ValueError:
            raise ValidationError({'date_from': 'YYYY-MM-DD.'}) from None
    return qs


SCREENING_FIELDS = ('screening_id', 'screened_name', 'id_number_prefix', 'list_source', 'match_type', 'risk_score',
                    'deal_lock_id', 'org_id', 'status', 'screened_at', 'reviewed_by_id', 'reviewed_at',
                    'review_note')


def _screening(sr) -> dict:
    return {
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
        'reviewed_by_id':   str(sr.reviewed_by_id) if sr.reviewed_by_id else None,
        'reviewed_at':      sr.reviewed_at,
        'review_note':      sr.review_note,
    }


class PrivacyAuditLogView(APIView):
    permission_classes = [ComplianceOrOrgAdmin]

    @API.privacy_log
    def get(self, request):
        return Response([_privacy_entry(e) for e in _privacy_rows(request)[:200]])


class RightToBeForgottenView(APIView):
    permission_classes = [ComplianceOrOrgAdmin]

    @API.rtbf
    def post(self, request):
        import re
        from apps.core.body import text                              # QA-BE-009
        phone = text(request.data, 'phone_e164')
        reason = text(request.data, 'reason', strip=False)

        if not re.match(r'^\+\d{7,15}$', phone):
            return _refused('rtbf.invalid_phone', 'Invalid E.164 phone number.')

        org = get_admin_org(request.user)
        if request.user.role != 'admin' and org is None:
            return _refused('rtbf.no_organization', 'No organization found.')

        try:
            from apps.compliance.erasure import RTBFOrchestrator, refusal_code
            req = RTBFOrchestrator().initiate(phone, org, requested_by_user=request.user)
        except ValueError as e:
            return _refused(refusal_code(str(e)), str(e))

        from apps.compliance.tasks import execute_rtbf_erasure
        execute_rtbf_erasure.delay(str(req.id))

        return Response({'request_id': str(req.id)}, status=status.HTTP_202_ACCEPTED)


def _refused(code: str, detail: str):
    """400 with a stable ``code`` beside the English ``detail`` (FBG-115)."""
    return Response({'detail': detail, 'code': code, 'error_info': {'status': 400, 'code': code, 'message': detail}},
                    status=status.HTTP_400_BAD_REQUEST)


def _erasure(req) -> dict:
    return {
        'id': str(req.id),
        'status': req.status,
        'regulation': req.regulation,
        'request_source': req.request_source,
        'requested_at': req.requested_at,
        'completed_at': req.completed_at,
        'erasure_scope': req.erasure_scope,
    }


class RTBFListView(APIView):
    """
    GET /compliance/rtbf/ — erasure requests, newest first (FBG-116). No personal data: who the
    request was about stays out. Super and compliance admins see every request (``?org=`` narrows to those an
    organization started); an organization's owner sees the requests their organization started.
    """
    permission_classes = [ComplianceOrOrgAdmin]

    @API.rtbf_list
    def get(self, request):
        import uuid
        from apps.core.permissions import _membership_role_by_id
        from apps.core.query_params import limit_offset
        from rest_framework.exceptions import PermissionDenied, ValidationError
        qs = DataDeletionRequest.objects.order_by('-requested_at')
        started = _erasures_started()
        if request.user.role == 'admin':
            if (org_id := request.query_params.get('org')):
                try:
                    started = started.filter(organization_id=str(uuid.UUID(org_id)))
                except ValueError:
                    raise ValidationError({'org': 'Must be an organization id.'}) from None
                qs = qs.filter(id__in=_request_ids(started))
        else:
            org = get_admin_org(request.user)
            # Same rule as one request (RTBFStatusView): the organization's owner.
            if org is None or _membership_role_by_id(request.user, org.pk) != 'owner':
                raise PermissionDenied("Only the organization's owner sees its erasure requests.")
            qs = qs.filter(id__in=_request_ids(started.filter(organization_id=str(org.pk))))
        S = DataDeletionRequest.Status
        if (wanted := request.query_params.get('status')):
            if wanted not in S.values:
                raise ValidationError({'status': f'One of {", ".join(S.values)}.'})
            qs = qs.filter(status=wanted)
        limit, offset = limit_offset(request.query_params, default=50, maximum=200)
        return Response({'count': qs.count(), 'limit': limit, 'offset': offset,
                         'results': [_erasure(r) for r in qs[offset:offset + limit]]})


def _request_ids(log_rows) -> list:
    import uuid
    ids = []
    for value in log_rows.values_list('meta__request_id', flat=True):
        try:
            ids.append(uuid.UUID(str(value)))
        except ValueError:
            continue
    return ids


class RTBFStatusView(APIView):
    permission_classes = [ComplianceOrOrgAdmin]

    @API.rtbf_status
    def get(self, request, request_id):
        try:
            req = DataDeletionRequest.objects.get(id=request_id)
        except DataDeletionRequest.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        if request.user.role != 'admin':
            org = get_admin_org(request.user)
            from apps.core.permissions import _membership_role_by_id
            # The same rule as the list: the owner, for requests their organization started. (The role
            # checked used to be that of the person being erased, so no owner could follow a request.)
            if org is None or _membership_role_by_id(request.user, org.pk) != 'owner':
                return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)
            if not _erasures_started().filter(organization_id=str(org.pk), meta__request_id=str(req.id)).exists():
                return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        return Response(_erasure(req))


def _csv_cell(value):
    """QA-BE-016: names here are typed by users (a buyer's own name is screened); neutralise spreadsheet
    formulas as the organization exports do (FBG-143)."""
    from apps.reports.exports import _safe
    return _safe(value)


class PrivacyAuditExportView(APIView):
    permission_classes = [ComplianceOrOrgAdmin]

    @API.privacy_export
    def get(self, request):
        qs = _privacy_rows(request)

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(['id', 'action', 'subject_identifier', 'jurisdiction',
                         'regulation', 'is_sensitive', 'created_at'])
        for e in qs.iterator():
            row = _privacy_entry(e)
            writer.writerow([_csv_cell(row[k]) for k in ('id', 'action', 'subject_identifier', 'jurisdiction',
                                                          'regulation', 'is_sensitive', 'created_at')])

        response = HttpResponse(buf.getvalue(), content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="privacy_audit.csv"'
        response['Cache-Control'] = 'private, no-store'                              # personal data
        return response


class PIIDetectionSummaryView(APIView):
    permission_classes = [ComplianceOrOrgAdmin]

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
    permission_classes = [ComplianceOrOrgAdmin]

    @API.screenings
    def get(self, request):
        return Response([_screening(sr) for sr in _screening_rows(request)[:200]])


class ComplianceScreeningDetailView(APIView):
    """GET /compliance/screenings/<uuid:screening_id>/ — single result."""
    permission_classes = [ComplianceOrOrgAdmin]

    @API.screening
    def get(self, request, screening_id):
        sr = _org_rows(request, SanctionScreeningResult.objects.all()).filter(screening_id=screening_id).first()
        if sr is None:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(_screening(sr))


class ComplianceScreeningReviewView(APIView):
    """
    POST /compliance/screenings/<uuid:screening_id>/review/ — a compliance admin clears or confirms a
    flagged (or automatically blocked) result, with a note (FBG-113, owner decision 2026-12-08). Super
    and compliance admins only. The outcome becomes the result's status; nothing else changes. A
    reviewed result may be reviewed again (a mistake is corrected the same way); a result that was
    clear from the start is refused.
    """
    permission_classes = [PlatformCompliance]
    OUTCOMES = (SanctionScreeningResult.ScreeningStatus.CLEAR, SanctionScreeningResult.ScreeningStatus.BLOCKED)

    @API.screening_review
    def post(self, request, screening_id):
        from django.db import transaction
        from apps.core.errors import ApiError
        from apps.core.models import AuditLog
        outcome = str(request.data.get('outcome') or '')
        note = str(request.data.get('note') or '').strip()
        errors = {}
        if outcome not in self.OUTCOMES:
            errors['outcome'] = 'clear or blocked.'
        if not note:
            errors['note'] = 'Required.'
        elif len(note) > 2000:
            errors['note'] = 'At most 2000 characters.'
        if errors:
            from rest_framework.exceptions import ValidationError
            raise ValidationError(errors)
        with transaction.atomic():
            sr = SanctionScreeningResult.objects.select_for_update().filter(screening_id=screening_id).first()
            if sr is None:
                return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
            if sr.status == SanctionScreeningResult.ScreeningStatus.CLEAR and sr.reviewed_at is None:
                raise ApiError('Only a flagged or blocked result is reviewed.', 'screening.not_flagged', 409)
            before = {'status': sr.status, 'review_note': sr.review_note}
            sr.status, sr.review_note = outcome, note
            sr.reviewed_by, sr.reviewed_at = request.user, timezone.now()
            sr.save(update_fields=['status', 'review_note', 'reviewed_by', 'reviewed_at'])
            AuditLog.log(actor=request.user, action=AuditLog.Action.UPDATE, target=sr,
                         detail='screening.reviewed', before=before,
                         after={'status': outcome, 'review_note': note}, request=request)
        return Response(_screening(sr))


def _sanction_state(rec) -> dict:
    return {'name': rec.name, 'id_number_prefix': rec.id_number_prefix, 'id_type': rec.id_type,
            'list_source': rec.list_source, 'risk_level': rec.risk_level, 'is_active': rec.is_active}


def _audit_sanction(request, rec, action, code, before):
    """Every change to the sanctions list (FBG-117). Names are personal: they go in the redactable part."""
    AuditLog.log(actor=request.user, action=action, target=rec, detail=code, before=before,
                 after=_sanction_state(rec), request=request)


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
        from apps.compliance.aml_gateway import hash_id
        from apps.core.body import text                              # QA-BE-009
        name       = text(request.data, 'name')
        id_number  = text(request.data, 'id_number')
        id_type    = text(request.data, 'id_type')
        list_source = text(request.data, 'list_source', 'LOCAL')
        risk_level = text(request.data, 'risk_level', 'high')

        if not name:
            return Response({'detail': 'name is required.'}, status=status.HTTP_400_BAD_REQUEST)

        prefix   = id_number[:4] if id_number else ''
        id_hash  = hash_id(id_number) if id_number else ''

        record = ComplianceSanctionRecord.objects.create(
            name=name,
            id_number_prefix=prefix,
            id_number_hash=id_hash,
            id_type=id_type,
            list_source=list_source,
            risk_level=risk_level,
            added_by=request.user,
        )
        _audit_sanction(request, record, AuditLog.Action.CREATE, 'sanction.added', None)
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

        before = _sanction_state(rec)
        for field in ('name', 'list_source', 'risk_level', 'id_type'):
            if field in request.data:
                setattr(rec, field, request.data[field])
        rec.save()
        _audit_sanction(request, rec, AuditLog.Action.UPDATE, 'sanction.updated', before)
        return Response({'id': str(rec.id), 'is_active': rec.is_active})

    @API.sanction_delete
    def delete(self, request, record_id):
        try:
            rec = ComplianceSanctionRecord.objects.get(id=record_id)
        except ComplianceSanctionRecord.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        before = _sanction_state(rec)
        rec.is_active = False
        rec.save(update_fields=['is_active'])
        _audit_sanction(request, rec, AuditLog.Action.DELETE, 'sanction.deactivated', before)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ComplianceReportExportView(APIView):
    """GET /compliance/export/ — org-scoped CSV of screening results."""
    permission_classes = [ComplianceOrOrgAdmin]

    @API.screenings_export
    def get(self, request):
        qs = _screening_rows(request)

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
            writer.writerow([_csv_cell(v) for v in row])

        response = HttpResponse(buf.getvalue(), content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="compliance_screenings.csv"'
        response['Cache-Control'] = 'private, no-store'                              # personal data
        return response
