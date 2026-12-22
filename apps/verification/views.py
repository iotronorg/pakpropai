import json
import logging

from django.db.models import Q
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from datetime import timedelta
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import openapi as API
from .models import Verification, DocumentScan, FraudBlacklist
from drf_spectacular.utils import OpenApiResponse, extend_schema

from .serializers import REVIEWABLE_FIELDS, DocumentReviewSerializer, DocumentScanSerializer, VerificationSerializer
from .services import FraudCheckService, VerificationSignalService
from .tasks import notify_verification_status_change
from apps.core.webhooks import counted, mark
from apps.core.errors import ApiError
from apps.core.throttles import FraudCheckThrottle, BulkOperationThrottle


def _stripe_key() -> str:
    from apps.config.services import stripe_secret_key   # late: avoids an import cycle at startup
    return stripe_secret_key()

logger = logging.getLogger(__name__)


class IsAdmin(IsAuthenticated):
    """Verification and fraud desk: super, ops and compliance admins (FBG-109, matrix §5.2 Marketplace)."""
    def has_permission(self, request, view):
        from apps.core.permissions import is_platform_role
        return super().has_permission(request, view) and is_platform_role(request.user, 'ops_admin',
                                                                          'compliance_admin')


def _audit_decision(request, verification, old_status, detail):
    from apps.core.models import AuditLog
    action = AuditLog.Action.APPROVE if verification.status == Verification.Status.PASSED else AuditLog.Action.REJECT
    AuditLog.log(actor=request.user, action=action, target=verification, detail=detail,
                 before={'status': old_status}, after={'status': verification.status}, request=request)


# ── Fraud check (existing, unchanged) ────────────────────────────────────────

def _fraud_market(request) -> str | None:
    """FBG-165: the market asked for, else the active organization's; None when neither is known."""
    from apps.markets.registry import MARKET_REGISTRY
    value = request.data.get('market')
    if value:
        code = str(value).strip().upper()
        if code not in MARKET_REGISTRY:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'market': [f'Unknown market {code[:8]!r}.']})
        return code
    from apps.core.permissions import get_user_org
    org = get_user_org(request.user)
    return (getattr(org, 'market_id', None) or getattr(org, 'country', None) or '').upper() or None


class FraudCheckView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [FraudCheckThrottle]

    @API.fraud_check
    def post(self, request):
        from apps.core.body import text
        query = text(request.data, 'query')                          # QA-BE-009
        if not query:
            raise ApiError('query is required', 'verification.query_required', 400)
        if len(query) > 500:
            raise ApiError('query too long (max 500 chars)', 'verification.query_too_long', 400)
        from apps.ai.lang import web_language
        from apps.core.permissions import get_user_org
        language = web_language(request.data.get('language'), field='language')
        result = FraudCheckService.check(query, user=request.user, market=_fraud_market(request), language=language,
                                         organization=get_user_org(request.user))
        return Response(result)


# ── Verification queue ────────────────────────────────────────────────────────

class VerificationQueueView(APIView):
    permission_classes = [IsAuthenticated]

    @API.queue
    def get(self, request):
        from rest_framework.pagination import PageNumberPagination
        qs = _queue_for(request)
        s = request.query_params.get('status')
        if s:
            qs = qs.filter(status=s)
        page = PageNumberPagination()                                                  # FBG-109: paged
        page.page_size_query_param, page.max_page_size = 'page_size', 100
        rows = page.paginate_queryset(qs.order_by('-created_at', '-pk'), request, view=self)
        return page.get_paginated_response(VerificationSerializer(rows, many=True).data)


def _queue_for(request):
    """Verifications the caller may read: agents their listings', organizations theirs, platform desk all."""
    role = request.user.role
    if role not in ('admin', 'agent', 'developer'):
        raise ApiError('Not authorized.', 'verification.not_authorized', 403)
    if role == 'admin' and not IsAdmin().has_permission(request, None):
        raise ApiError('Not authorized.', 'verification.not_authorized', 403)

    qs = (
        Verification.objects
        .select_related('property', 'requested_by', 'reviewer')
        .prefetch_related('document_scans')
    )

    # Scope by role: agents see only their own property verifications;
    # developers see only their org's; admins see all.
    if role == 'agent':
        try:
            qs = qs.filter(property__assigned_agent=request.user.agent_profile)
        except Exception:
            qs = qs.none()
    elif role == 'developer':
        org = _admin_org(request.user)
        qs = qs.filter(property__organization=org) if org else qs.none()
    # admin: no additional filter
    return qs


class VerificationReviewView(APIView):
    """GET: one queue entry (FBG-109). PATCH (verification desk): decide it and update the listing's legal_status."""
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        return [IsAdmin()] if self.request.method != 'GET' else super().get_permissions()

    @extend_schema(operation_id='verification_queue_item', responses={200: VerificationSerializer,
                                                                      403: OpenApiResponse(description='Not yours'),
                              404: OpenApiResponse(description='Unknown')})
    def get(self, request, pk):
        v = _queue_for(request).filter(pk=pk).first()
        if v is None:
            raise ApiError('Not found.', 'verification.not_found', 404)
        return Response(VerificationSerializer(v).data)

    @API.review
    @transaction.atomic
    def patch(self, request, pk):
        try:
            verification = (
                Verification.objects.select_for_update(of=('self',))
                .select_related('property')
                .prefetch_related('document_scans')
                .get(pk=pk)
            )
        except Verification.DoesNotExist:
            raise ApiError('Not found.', 'verification.not_found', 404)

        new_status = request.data.get('status')
        if new_status not in (Verification.Status.PASSED, Verification.Status.FAILED,
                               Verification.Status.DISPUTED):
            raise ApiError('status must be passed, failed, or disputed.', 'verification.invalid_status', 400)

        old_status = verification.status
        verification.status      = new_status
        verification.notes       = request.data.get('notes', verification.notes)
        verification.reviewer    = request.user
        verification.verified_at = timezone.now()
        verification.signal_score = VerificationSignalService.compute_score(verification)
        verification.save()

        # mirror result onto the property legal_status
        prop = verification.property
        if new_status == Verification.Status.PASSED:
            prop.legal_status = 'verified'
        elif new_status == Verification.Status.FAILED:
            prop.legal_status = 'unverified'
        elif new_status == Verification.Status.DISPUTED:
            prop.legal_status = 'disputed'
        prop.save(update_fields=['legal_status'])
        _audit_decision(request, verification, old_status,                              # FBG-109
                        f'Verification {new_status}' + (f': {verification.notes[:300]}' if verification.notes else ''))

        # QA-BE-058: the notice is saved with the decision (inbox row and outbox); a queued task could be lost.
        notify_verification_status_change(str(verification.pk))

        if new_status == Verification.Status.PASSED:
            from .tasks import generate_certificate_task
            pk = str(verification.pk)                                  # lost → redrive_missing_certificates
            transaction.on_commit(lambda: generate_certificate_task.delay(pk), robust=True)

        return Response(VerificationSerializer(verification).data)


# ── Document scans ────────────────────────────────────────────────────────────

class DocumentScanListView(APIView):
    permission_classes = [IsAuthenticated]

    @API.scans
    def get(self, request):
        role = request.user.role
        if role not in ('admin', 'agent', 'developer'):
            raise ApiError('Not authorized.', 'verification.not_authorized', 403)
        if role == 'admin' and not IsAdmin().has_permission(request, None):     # QA-BE-022: as the queue (KI-159)
            raise ApiError('Not authorized.', 'verification.not_authorized', 403)

        qs = DocumentScan.objects.select_related('user', 'verification').all()

        if role == 'agent':
            try:
                from apps.properties.models import Property
                agent_prop_ids = Property.objects.filter(
                    owner=request.user
                ).values_list('id', flat=True)
                qs = qs.filter(verification__property_id__in=agent_prop_ids)
            except Exception:
                qs = qs.none()
        elif role == 'developer':
            org = _admin_org(request.user)
            qs = qs.filter(verification__property__organization=org) if org else qs.none()

        # Filters
        if verification_id := request.query_params.get('verification'):
            if verification_id == 'none':                                          # FBG-136: not linked yet
                qs = qs.filter(verification__isnull=True)
            else:
                qs = qs.filter(verification_id=verification_id)
        if doc_type := request.query_params.get('document_type'):
            qs = qs.filter(document_type=doc_type)
        if scan_status := request.query_params.get('status'):
            qs = qs.filter(status=scan_status)
        if review := request.query_params.get('review_status'):          # T-4070 review queue
            qs = qs.filter(review_status=review)

        from rest_framework.pagination import PageNumberPagination
        page = PageNumberPagination()                                                  # FBG-127: paged, newest first
        page.page_size_query_param, page.max_page_size = 'page_size', 100
        rows = page.paginate_queryset(qs.order_by('-created_at', '-pk'), request, view=self)
        return page.get_paginated_response(DocumentScanSerializer(rows, many=True).data)


class DocumentScanDetailView(APIView):
    """GET /verification/documents/<id>/ — single document scan detail."""
    permission_classes = [IsAuthenticated]

    @API.scan_detail
    def get(self, request, pk):
        role = request.user.role
        if role not in ('admin', 'agent', 'developer'):
            raise ApiError('Not authorized.', 'verification.not_authorized', 403)
        if role == 'admin' and not IsAdmin().has_permission(request, None):     # QA-BE-022: as the queue (KI-159)
            raise ApiError('Not authorized.', 'verification.not_authorized', 403)
        try:
            scan = DocumentScan.objects.select_related('user', 'verification').get(pk=pk)
        except DocumentScan.DoesNotExist:
            raise ApiError('Not found.', 'verification.not_found', 404)
        if role == 'agent':
            from apps.properties.models import Property
            agent_prop_ids = Property.objects.filter(owner=request.user).values_list('id', flat=True)
            if not DocumentScan.objects.filter(
                pk=pk, verification__property_id__in=agent_prop_ids
            ).exists():
                raise ApiError('Not authorized.', 'verification.not_authorized', 403)
        elif role == 'developer':
            org = _admin_org(request.user)
            if org is None:
                raise ApiError('Not authorized.', 'verification.not_authorized', 403)
            if not DocumentScan.objects.filter(
                pk=pk, verification__property__organization=org
            ).exists():
                raise ApiError('Not authorized.', 'verification.not_authorized', 403)
        return Response(DocumentScanSerializer(scan).data)


class LinkDocumentToVerificationView(APIView):
    """Link a DocumentScan to a Verification and recompute signal score."""
    permission_classes = [IsAdmin]

    @API.link_scan
    def post(self, request, scan_id, verification_id):
        try:
            scan = DocumentScan.objects.get(pk=scan_id)
        except DocumentScan.DoesNotExist:
            raise ApiError('Document scan not found.', 'verification.scan_not_found', 404)

        try:
            verification = (
                Verification.objects
                .prefetch_related('document_scans')
                .get(pk=verification_id)
            )
        except Verification.DoesNotExist:
            raise ApiError('Verification not found.', 'verification.not_found', 404)

        scan.verification = verification
        scan.save(update_fields=['verification'])

        # recompute signal score with the newly linked document
        VerificationSignalService.refresh(verification)

        return Response(VerificationSerializer(
            Verification.objects.prefetch_related('document_scans')
            .select_related('property', 'requested_by', 'reviewer')
            .get(pk=verification_id)
        ).data)


# ── Fraud Monitoring Dashboard APIs ─────────────────────────────────────────

class FraudStatsView(APIView):
    """GET /verification/fraud/stats/ — aggregate numbers for the dashboard."""
    permission_classes = [IsAdmin]

    @API.fraud_stats
    def get(self, request):
        now     = timezone.now()
        day30   = now - timedelta(days=30)
        day7    = now - timedelta(days=7)

        suspicious_scans  = DocumentScan.objects.filter(status='suspicious').count()
        red_flag_scans    = DocumentScan.objects.exclude(red_flags=[]).count()
        disputed_props    = 0
        high_risk_props   = 0
        try:
            from apps.properties.models import Property
            disputed_props  = Property.objects.filter(legal_status='disputed').count()
            high_risk_props = Property.objects.filter(risk_level='high').count()
        except Exception:
            pass

        fraud_verifications = Verification.objects.exclude(fraud_flags=[]).count()
        blacklist_count     = FraudBlacklist.objects.filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now)
        ).count()

        recent_suspicious = DocumentScan.objects.filter(
            status='suspicious', created_at__gte=day7
        ).count()
        recent_fraud_verifs = Verification.objects.filter(
            created_at__gte=day30
        ).exclude(fraud_flags=[]).count()

        return Response({
            'suspicious_scans':      suspicious_scans,
            'red_flag_scans':        red_flag_scans,
            'fraud_verifications':   fraud_verifications,
            'disputed_properties':   disputed_props,
            'high_risk_properties':  high_risk_props,
            'blacklisted_tokens':    blacklist_count,
            'alerts_last_7_days':    recent_suspicious + recent_fraud_verifs,
        })


def _alert(code: str, flags, *, document_type=None, ai_score=None) -> dict:
    """FBG-165: what an alert's English ``detail`` says, as data."""
    return {'code': code, 'flags': [str(f) for f in flags or []], 'document_type': document_type, 'ai_score': ai_score}


class FraudAlertsView(APIView):
    """GET /verification/fraud/alerts/ — chronological feed of fraud signals."""
    permission_classes = [IsAdmin]

    @API.fraud_alerts
    def get(self, request):
        from apps.core.query_params import int_param
        limit = int_param(request.query_params, 'limit', 50, min_value=1, max_value=200)

        # suspicious document scans
        sus_scans = (
            DocumentScan.objects
            .filter(Q(status='suspicious') | ~Q(red_flags=[]))
            .select_related('user')
            .order_by('-created_at')[:limit]
        )
        scan_alerts = [
            {
                'id':        s.id,
                'type':      'document_scan',
                'severity':  'high' if s.status == 'suspicious' else 'medium',
                'phone':     s.phone or (s.user.phone if s.user else ''),
                'detail':    f"{s.get_document_type_display()} — {len(s.red_flags)} red flag(s): "
                             f"{', '.join(str(f) for f in s.red_flags[:3])}",
                **_alert('document_flags', s.red_flags, document_type=s.document_type),
                'owner':     s.owner_name,
                'created_at': s.created_at.isoformat(),
            }
            for s in sus_scans
        ]

        # verifications with fraud flags
        fraud_verifs = (
            Verification.objects
            .exclude(fraud_flags=[])
            .select_related('property', 'requested_by')
            .order_by('-created_at')[:limit]
        )
        verif_alerts = [
            {
                'id':        str(v.id),
                'type':      'verification',
                'severity':  'high',
                'phone':     v.requested_by.phone if v.requested_by else '',
                'detail':    f"Verification fraud flags: {', '.join(str(f) for f in v.fraud_flags[:3])}",
                **_alert('verification_flags', v.fraud_flags),
                'owner':     v.property.title,
                'created_at': v.created_at.isoformat(),
            }
            for v in fraud_verifs
        ]

        # high-risk properties (recent)
        prop_alerts = []
        try:
            from apps.properties.models import Property
            high_risk = (
                Property.objects
                .filter(risk_level='high')
                .select_related('owner')
                .order_by('-created_at')[:20]
            )
            prop_alerts = [
                {
                    'id':        str(p.id),
                    'type':      'property',
                    'severity':  'medium',
                    'phone':     p.owner.phone if p.owner else '',
                    'detail':    'High-risk property — ' + ('no AI score yet' if p.ai_score is None
                                                            else f'AI score: {p.ai_score}'),
                    **_alert('high_risk_listing', [], ai_score=p.ai_score),
                    'owner':     p.title,
                    'created_at': p.created_at.isoformat(),
                }
                for p in high_risk
            ]
        except Exception:
            pass

        all_alerts = sorted(
            scan_alerts + verif_alerts + prop_alerts,
            key=lambda a: a['created_at'],
            reverse=True,
        )[:limit]

        return Response({'count': len(all_alerts), 'results': all_alerts})


class FraudBlacklistView(APIView):
    """GET/POST /verification/fraud/blacklist/ — list and add blacklist tokens."""
    permission_classes = [IsAdmin]

    @API.blacklist_list
    def get(self, request):
        now     = timezone.now()
        entries = FraudBlacklist.objects.select_related('added_by').filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now)
        ).order_by('-created_at')
        data = [
            {
                'id':         e.id,
                'token':      e.token,
                'reason':     e.reason,
                'added_by':   e.added_by.phone if e.added_by else 'system',
                'expires_at': e.expires_at.isoformat() if e.expires_at else None,
                'created_at': e.created_at.isoformat(),
            }
            for e in entries
        ]
        return Response({'count': len(data), 'results': data})

    @API.blacklist_add
    def post(self, request):
        from apps.core.models import AuditLog
        # Words, whitespace collapsed: a phrase matches the same words in a query (FBG-110).
        token      = ' '.join(str(request.data.get('token') or '').lower().split())
        reason     = str(request.data.get('reason') or '').strip()
        try:
            ttl_days = int(request.data.get('ttl_days') or 0)
        except (ValueError, TypeError):
            return Response({'detail': 'ttl_days must be an integer.'}, status=400)
        if ttl_days > 3650:
            return Response({'detail': 'ttl_days cannot exceed 3650 (10 years).'}, status=400)
        expires_at = None

        if not token:
            return Response({'detail': 'token is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(token.split()) > FraudCheckService.MAX_PHRASE_WORDS:
            return Response({'detail': f'At most {FraudCheckService.MAX_PHRASE_WORDS} words.',
                             'code': 'blacklist.too_many_words'}, status=status.HTTP_400_BAD_REQUEST)
        if not reason:
            return Response({'detail': 'reason is required.', 'code': 'blacklist.reason_required'},
                            status=status.HTTP_400_BAD_REQUEST)

        if ttl_days > 0:
            expires_at = timezone.now() + timedelta(days=ttl_days)

        existing = FraudBlacklist.objects.filter(token_index=FraudBlacklist.index(token)).first()
        before = _blacklist_state(existing) if existing else None
        if existing is None:
            entry, created = FraudBlacklist.objects.create(token=token, reason=reason, added_by=request.user,
                                                           expires_at=expires_at), True
        else:
            # The first person to list it stays ``added_by``; who changed it is in the audit trail.
            existing.reason, existing.expires_at = reason, expires_at
            existing.save()
            entry, created = existing, False
        # sync_to_cache is called by model.save()
        AuditLog.log(actor=request.user, action=AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE,
                     target=entry, detail='fraud_blacklist.added' if created else 'fraud_blacklist.updated',
                     before=before, after=_blacklist_state(entry), request=request)

        return Response({
            'id':         entry.id,
            'token':      entry.token,
            'reason':     entry.reason,
            'expires_at': entry.expires_at.isoformat() if entry.expires_at else None,
            'created':    created,
        }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


def _blacklist_state(entry) -> dict:
    """What the audit keeps of an entry: never the token itself (a phone or CNIC is personal data)."""
    return {'reason': entry.reason, 'expires_at': entry.expires_at.isoformat() if entry.expires_at else None}


class FraudBlacklistDeleteView(APIView):
    """DELETE /verification/fraud/blacklist/<id>/ — remove a token."""
    permission_classes = [IsAdmin]

    @API.blacklist_delete
    def delete(self, request, pk):
        try:
            entry = FraudBlacklist.objects.get(pk=pk)
        except FraudBlacklist.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        from apps.core.models import AuditLog
        AuditLog.log(actor=request.user, action=AuditLog.Action.DELETE, target=entry,
                     detail='fraud_blacklist.removed', before=_blacklist_state(entry), request=request)
        entry.delete()  # removes from Redis cache via model.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class FlaggedUsersView(APIView):
    """GET /verification/fraud/users/ — users with suspicious activity."""
    permission_classes = [IsAdmin]

    @API.flagged_users
    def get(self, request):
        # Users who submitted suspicious document scans
        suspicious_user_phones = (
            DocumentScan.objects
            .filter(Q(status='suspicious') | ~Q(red_flags=[]))
            .values_list('phone', flat=True)
            .distinct()
        )

        # Users who own high-risk properties
        flagged_owner_ids = set()
        try:
            from apps.properties.models import Property
            flagged_owner_ids = set(
                Property.objects
                .filter(Q(risk_level='high') | Q(legal_status='disputed'))
                .values_list('owner_id', flat=True)
            )
        except Exception:
            pass

        # WhatsApp sessions with very high message counts (potential spam/probe)
        from apps.whatsapp.models import WhatsAppSession
        heavy_users = (
            WhatsAppSession.objects
            .filter(message_count__gte=50)
            .select_related('user')
            .order_by('-message_count')[:30]
        )

        result = []

        # Build from suspicious scans
        seen_phones = set()
        scan_qs = (
            DocumentScan.objects
            .filter(Q(status='suspicious') | ~Q(red_flags=[]))
            .select_related('user')
            .order_by('-created_at')
        )
        for scan in scan_qs:
            phone = scan.phone or (scan.user.phone if scan.user else '')
            if not phone or phone in seen_phones:
                continue
            seen_phones.add(phone)
            result.append({
                'phone':   phone,
                'reason':  'Suspicious document scan',
                'flags':   scan.red_flags[:3],
                'risk':    'high' if scan.status == 'suspicious' else 'medium',
                'last_seen': scan.created_at.isoformat(),
            })

        # Heavy WhatsApp users not already listed
        for session in heavy_users:
            phone = session.phone
            if phone in seen_phones:
                continue
            seen_phones.add(phone)
            result.append({
                'phone':   phone,
                'reason':  f'High message volume ({session.message_count} messages)',
                'flags':   [],
                'risk':    'low',
                'last_seen': session.last_message_at.isoformat(),
            })

        result.sort(key=lambda u: ('low', 'medium', 'high').index(u['risk']), reverse=True)
        return Response({'count': len(result), 'results': result[:100]})


class BulkRejectVerificationsView(APIView):
    """
    POST /verification/bulk-reject/
    Body: {"verification_ids": ["uuid1", ...], "notes": "reason"}
    Admin-only: reject multiple pending verifications in one call.
    """
    permission_classes = [IsAdmin]
    throttle_classes = [BulkOperationThrottle]

    @API.bulk_reject
    def post(self, request):
        from apps.core.body import text, uuid_list                   # QA-BE-009
        ids   = uuid_list(request.data, 'verification_ids')
        notes = text(request.data, 'notes', strip=False)

        if not ids:
            raise ApiError('verification_ids (list) is required.', 'verification.ids_required', 400)

        qs = Verification.objects.filter(
            id__in=ids,
            status=Verification.Status.PENDING,
        )

        count = 0
        for pk in qs.values_list('pk', flat=True):
            # QA-BE-058: each decision is saved with its notice, and one made meanwhile is left alone.
            with transaction.atomic():
                v = (Verification.objects.select_for_update(of=('self',)).select_related('property')
                     .filter(pk=pk, status=Verification.Status.PENDING).first())
                if v is None:
                    continue
                v.status      = Verification.Status.FAILED
                v.notes       = notes
                v.reviewer    = request.user
                v.verified_at = timezone.now()
                v.save()

                if v.property:
                    v.property.legal_status = 'unverified'
                    v.property.save(update_fields=['legal_status'])
                _audit_decision(request, v, Verification.Status.PENDING,                # FBG-109
                                'Verification failed (bulk reject)' + (f': {str(notes)[:300]}' if notes else ''))
                notify_verification_status_change(str(v.pk))
            count += 1

        return Response({'rejected': count})


class TrustCertificateView(APIView):
    """GET /verification/<property_id>/certificate/ — return trust certificate URL."""
    permission_classes = [IsAuthenticated]

    @API.certificate
    def get(self, request, property_id):
        role = request.user.role

        if role == 'agent':
            return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)

        try:
            from apps.properties.models import Property
            prop = Property.objects.select_related('organization').get(pk=property_id)
        except Property.DoesNotExist:
            return Response({'detail': 'Property not found.'}, status=status.HTTP_404_NOT_FOUND)

        if role == 'developer':
            org = _admin_org(request.user)
            if org is None:
                return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)
            if prop.organization_id != org.pk:
                return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)

        verification = (
            Verification.objects
            .filter(property=prop, status=Verification.Status.PASSED)
            .order_by('-verified_at')
            .first()
        )

        if not verification:
            return Response(
                {'detail': 'No passed verification found for this property.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not verification.certificate_url:
            return Response(
                {'detail': 'Certificate is being generated.'},
                status=status.HTTP_202_ACCEPTED,
            )

        return Response({
            'property_id':      str(property_id),
            'certificate_url':  verification.certificate_url,
            'verified_at':      verification.verified_at.isoformat() if verification.verified_at else None,
            'signal_score':     verification.signal_score,
        })


# ── ID Verification (Jumio / Onfido / Stripe Identity) ───────────────────────

class IDVerificationSessionView(APIView):
    """
    POST /verification/id-verify/
    Create a hosted ID-verification session for the current user's org market.
    Returns session_url to redirect the user to the provider's hosted page.
    """
    permission_classes = [IsAuthenticated]

    @API.id_session
    def post(self, request):
        from apps.markets.registry import get_verification_provider
        from apps.core.permissions import get_user_org

        from apps.markets.services import default_country, org_country as _org_country
        org_country = default_country()
        try:
            org = get_user_org(request.user)
            if org:
                org_country = _org_country(org)
        except Exception:
            pass

        provider = get_verification_provider(org_country)

        if not provider.supported:
            return Response(
                {
                    'supported': False,
                    'detail': (
                        f'ID verification is not available for your market ({org_country}). '
                        'Use the WhatsApp document flow instead.'
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not provider.is_configured():
            logger.warning('IDVerificationSessionView: %s not configured for country=%s', provider.name, org_country)
            return Response(
                {'supported': False, 'detail': 'Verification provider credentials are not configured. Contact support.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        doc_type     = request.data.get('doc_type', 'passport')
        redirect_url = request.data.get('redirect_url', '')

        try:
            session = provider.create_session(
                user_id      = str(request.user.id),
                doc_type     = doc_type,
                redirect_url = redirect_url,
            )
        except Exception as exc:
            logger.error('IDVerificationSessionView: %s session creation failed: %s', provider.name, exc)
            return Response(
                {'detail': 'Verification service error. Please try again.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # Record the session so the webhook can look it up later
        DocumentScan.objects.create(
            user              = request.user,
            document_type     = DocumentScan.DocType.PASSPORT if 'passport' in doc_type.lower() else DocumentScan.DocType.OTHER,
            registration_number = session.session_id,
            status            = DocumentScan.Status.UNREADABLE,
            extracted_fields  = {'provider': provider.name, 'session_id': session.session_id},
        )

        return Response({
            'supported':   True,
            'provider':    session.provider,
            'session_id':  session.session_id,
            'session_url': session.session_url,
        }, status=status.HTTP_201_CREATED)


class DocumentScanReviewView(APIView):
    """POST /verification/documents/<id>/review/ — staff confirm (with corrections) or reject an OCR reading (T-4070)."""
    permission_classes = [IsAdmin]

    @extend_schema(request=DocumentReviewSerializer, responses={200: DocumentScanSerializer,
                                                                409: OpenApiResponse(description='Already reviewed')})
    def post(self, request, pk):
        from django.db import transaction
        s = DocumentReviewSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        with transaction.atomic():
            scan = DocumentScan.objects.select_for_update().filter(pk=pk).first()
            if scan is None:
                raise ApiError('Not found.', 'verification.not_found', 404)
            if scan.review_status != DocumentScan.Review.PENDING:
                raise ApiError('This reading was already reviewed.', 'verification.already_reviewed', 409)
            if scan.user_id == request.user.pk:
                raise ApiError('You cannot review your own document.', 'verification.own_document', 403)
            confirmed = d['decision'] == 'confirm'
            if confirmed:
                final = {f: getattr(scan, f) for f in REVIEWABLE_FIELDS}
                final.update(d['fields'])
                for f, v in d['fields'].items():
                    setattr(scan, f, v)
                scan.reviewed_fields = {**final, 'corrected': sorted(d['fields'])}
            scan.review_status = DocumentScan.Review.CONFIRMED if confirmed else DocumentScan.Review.REJECTED
            scan.reviewed_by, scan.reviewed_at, scan.review_note = request.user, timezone.now(), d['note']
            scan.save()
            from apps.core.models import AuditLog
            AuditLog.objects.create(actor=request.user, action=AuditLog.Action.UPDATE, target_model='DocumentScan',
                                    target_id=str(scan.pk),
                                    detail=f"{d['decision']}; corrected: {', '.join(sorted(d['fields'])) or 'none'}")
        return Response(DocumentScanSerializer(scan).data)


def _apply_verification_result(session_id: str, result) -> bool:
    """Find DocumentScan by session_id and update its status. Returns True if found."""
    scan = DocumentScan.objects.filter(registration_number=session_id).first()
    if not scan:
        return False
    scan.status = DocumentScan.Status.CLEAN if result.status == 'approved' else DocumentScan.Status.SUSPICIOUS
    scan.extracted_fields = {**scan.extracted_fields, **result.extracted_fields, 'verification_status': result.status}
    scan.red_flags        = result.red_flags
    scan.confidence       = 'HIGH' if result.confidence >= 0.8 else ('MEDIUM' if result.confidence >= 0.5 else 'LOW')
    scan.save(update_fields=['status', 'extracted_fields', 'red_flags', 'confidence'])
    return True


@method_decorator(csrf_exempt, name='dispatch')
class JumioWebhookView(APIView):
    """POST /verification/webhook/jumio/ — Jumio callback when verification completes."""
    permission_classes  = [AllowAny]
    authentication_classes = []

    @API.provider_callback
    def post(self, request):
        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            return Response({'detail': 'Bad JSON'}, status=status.HTTP_400_BAD_REQUEST)

        from .providers.jumio_provider import JumioVerificationProvider
        provider    = JumioVerificationProvider()
        # The callback carries no signature: it only says that a result is ready.
        # The result itself is read from Jumio's API with our credentials (KI-097).
        try:
            session_id, _ = provider.parse_webhook(payload)
            known = DocumentScan.objects.filter(registration_number=session_id).exists()
        except (AttributeError, TypeError):
            return Response({'detail': 'Bad payload.'}, status=status.HTTP_400_BAD_REQUEST)
        if not known:
            return Response({'received': True, 'activated': False})
        try:
            result = provider.poll_result(session_id)
        except Exception as exc:
            logger.error('JumioWebhookView: result of session=%s not readable: %s', session_id, exc)
            result = None
        if result is None or result.status == 'pending':      # Jumio sends the callback again
            return Response({'detail': 'Result not available.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        found = _apply_verification_result(session_id, result)
        logger.info('JumioWebhookView: session=%s status=%s found=%s', session_id, result.status, found)
        return Response({'received': True, 'activated': found})


@method_decorator(csrf_exempt, name='dispatch')
class OnfidoWebhookView(APIView):
    """POST /verification/webhook/onfido/ — Onfido check.completed callback."""
    permission_classes  = [AllowAny]
    authentication_classes = []

    @API.provider_callback
    @counted('onfido')
    def post(self, request):
        raw = request.body
        sig = request.headers.get('X-SHA2-Signature', '')

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return Response({'detail': 'Bad JSON'}, status=status.HTTP_400_BAD_REQUEST)

        from .providers.onfido_provider import OnfidoVerificationProvider
        provider = OnfidoVerificationProvider()

        if not provider.verify_webhook_signature(raw, sig):
            logger.warning('OnfidoWebhookView: invalid signature')
            mark(request, 'invalid_sig')
            return Response({'detail': 'Invalid signature.'}, status=status.HTTP_400_BAD_REQUEST)

        session_id, result = provider.parse_webhook(payload)
        found = _apply_verification_result(session_id, result) if session_id else False
        logger.info('OnfidoWebhookView: session=%s status=%s found=%s', session_id, result.status, found)
        return Response({'received': True, 'activated': found})


@method_decorator(csrf_exempt, name='dispatch')
class StripeIdentityWebhookView(APIView):
    """POST /verification/webhook/stripe-identity/ — Stripe Identity verification webhook."""
    permission_classes  = [AllowAny]
    authentication_classes = []

    @API.provider_callback
    @counted('stripe_identity')
    def post(self, request):
        import stripe
        from django.conf import settings

        raw = request.body
        sig = request.headers.get('Stripe-Signature', '')

        try:
            stripe.api_key = _stripe_key()
            secret = getattr(settings, 'STRIPE_IDENTITY_WEBHOOK_SECRET', '')
            event  = stripe.Webhook.construct_event(raw, sig, secret)
        except stripe.error.SignatureVerificationError:
            logger.warning('StripeIdentityWebhookView: invalid signature')
            mark(request, 'invalid_sig')
            return Response({'detail': 'Invalid signature.'}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            logger.error('StripeIdentityWebhookView: parse error: %s', exc)
            return Response({'detail': 'Bad request.'}, status=status.HTTP_400_BAD_REQUEST)

        if event['type'] not in ('identity.verification_session.verified',
                                  'identity.verification_session.requires_input'):
            return Response({'received': True})

        from .providers.stripe_identity_provider import StripeIdentityProvider
        provider = StripeIdentityProvider()
        from apps.billing.stripe_service import as_dict
        session_id, result = provider.parse_webhook(as_dict(event))
        found = _apply_verification_result(session_id, result) if session_id else False
        logger.info('StripeIdentityWebhookView: session=%s status=%s found=%s', session_id, result.status, found)
        return Response({'received': True, 'activated': found})


def _admin_org(user):
    from apps.core.permissions import get_admin_org
    return get_admin_org(user)
