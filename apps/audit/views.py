import logging

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import openapi as API
from .models import AuditBenchmark, PropertyAudit
from apps.core.errors import ApiError
from apps.core.permissions import PlatformSystem, is_platform_role

logger = logging.getLogger(__name__)


class IsAdmin(PlatformSystem):
    """Super or ops admin: ``admin.system`` (KI-160)."""


class AuditListView(APIView):
    """GET /audit/ — admin list of all property audits."""
    permission_classes = [IsAdmin]

    @API.audits
    def get(self, request):
        qs = PropertyAudit.objects.select_related('user').order_by('-created_at')[:100]
        return Response([{
            'id':               a.id,
            'phone':            a.phone,
            'city':             a.city,
            'location':         a.location,
            'property_type':    a.property_type,
            'area_size':          float(a.area_size) if a.area_size else None,
            'area_unit':          a.area_unit,
            'estimated_value':    a.estimated_value,
            'currency':           a.currency,
            'risk_score':       a.risk_score,
            'investment_grade': a.investment_grade,
            'liquidity_score':  a.liquidity_score,
            'has_pdf':          bool(a.pdf_file),
            'created_at':       a.created_at.isoformat(),
        } for a in qs])


class AuditPdfDownloadView(APIView):
    """GET /audit/download/<id>/ — redirect to the audit's PDF (FBG-133: the API's own sign-in, cookies included).

    The audit's own user, or a super or ops admin (KI-160). Was a plain Django view that saw only Django sessions, so the app's
    cookie sign-in got 403.
    """
    permission_classes = [IsAuthenticated]

    @API.download
    def get(self, request, audit_id):
        audit = PropertyAudit.objects.filter(id=audit_id).first()
        if audit is None:
            raise ApiError('Audit not found.', 'audit.not_found', 404)
        if audit.user_id != request.user.pk and not is_platform_role(request.user, 'ops_admin'):
            raise ApiError('Not authorized.', 'audit.not_authorized', 403)
        # QA-BE-019: the file itself, not a redirect. The redirect went to /media/ (not served in production)
        # or to a public URL; the PDF is now private at Cloudinary (owner 2026-12-15) or in the default storage.
        try:
            if audit.cloudinary_url:
                from apps.audit.tasks import _download_report
                from apps.core.private_files import SERVER_TTL, signed_url
                data = _download_report(signed_url(audit.cloudinary_url, SERVER_TTL))
            elif audit.pdf_file:
                with audit.pdf_file.open('rb') as f:
                    data = f.read()
            else:
                raise ApiError('This audit has no PDF.', 'audit.no_pdf', 404)
        except ApiError:
            raise
        except Exception as exc:
            logger.warning('audit %s PDF could not be read: %s', audit.pk, type(exc).__name__)
            raise ApiError('The PDF is not available right now. Please try again.', 'audit.pdf_unavailable', 502)
        resp = HttpResponse(data, content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="property-audit-{audit.pk}.pdf"'
        resp['Cache-Control'] = 'private, no-store'
        return resp



class _BenchmarkValues(serializers.Serializer):
    """FBG-133: the values a benchmark may hold; checked on create and on the merged row of an update."""
    price_per_unit_min = serializers.IntegerField(min_value=0)
    price_per_unit_max = serializers.IntegerField(min_value=0)
    size_unit = serializers.ChoiceField(AuditBenchmark.SizeUnit.choices)
    currency = serializers.RegexField(r'^[A-Za-z]{3}$', error_messages={'invalid': 'A three-letter ISO 4217 code.'})
    yield_pct = serializers.FloatField(min_value=0, max_value=100)
    appr_pct = serializers.FloatField(min_value=-100, max_value=100)
    liq_months = serializers.IntegerField(min_value=0, max_value=600)
    approved = serializers.BooleanField(allow_null=True)
    is_active = serializers.BooleanField()

    def validate(self, attrs):
        if attrs['price_per_unit_min'] > attrs['price_per_unit_max']:
            raise serializers.ValidationError(
                {'price_per_unit_max': 'Must be at least price_per_unit_min.'})
        attrs['currency'] = attrs['currency'].upper()
        return attrs


def _checked(values: dict) -> dict:
    v = _BenchmarkValues(data=values)
    v.is_valid(raise_exception=True)
    return v.validated_data


def _serialize_benchmark(b):
    return {
        'id':           b.id,
        'city':         b.city,
        'location_key': b.location_key,
        'price_per_unit_min': b.price_per_unit_min,
        'price_per_unit_max': b.price_per_unit_max,
        'size_unit':          b.size_unit,
        'currency':           b.currency,
        'country':            b.country,
        'yield_pct':    b.yield_pct,
        'appr_pct':     b.appr_pct,
        'liq_months':   b.liq_months,
        'approved':     b.approved,
        'is_active':    b.is_active,
        'updated_at':   b.updated_at.isoformat(),
    }


class BenchmarkListView(APIView):
    """
    GET  /audit/benchmarks/  — list all benchmarks (admin only)
    POST /audit/benchmarks/  — create a new benchmark (admin only)
    """
    permission_classes = [IsAdmin]

    @API.benchmarks
    def get(self, request):
        qs = AuditBenchmark.objects.all()
        city = request.query_params.get('city')
        if city:
            qs = qs.filter(city=city.lower().strip())
        return Response([_serialize_benchmark(b) for b in qs])

    @API.benchmark_create
    def post(self, request):
        data = request.data
        required = ('city', 'location_key', 'price_per_unit_min', 'price_per_unit_max', 'yield_pct', 'appr_pct', 'liq_months')
        missing = [f for f in required if f not in data]
        if missing:
            raise ApiError(f"Missing fields: {missing}", 'audit.benchmark_fields_missing', 400)

        from apps.markets.services import country_or_default, currency_for_country
        country = country_or_default(str(data.get('country') or ''))
        values = _checked({
            **{f: data[f] for f in required if f not in ('city', 'location_key')},
            'size_unit': data.get('size_unit') or AuditBenchmark.SizeUnit.MARLA,
            'currency': str(data.get('currency') or currency_for_country(country)),
            'approved': data.get('approved'), 'is_active': data.get('is_active', True)})
        if AuditBenchmark.objects.filter(
            country=country,
            city=data['city'].lower().strip(),
            location_key=data['location_key'].lower().strip(),
        ).exists():
            raise ApiError('A benchmark for this country + city + location_key already exists. Use PATCH to update it.', 'audit.benchmark_exists', 409)

        b = AuditBenchmark.objects.create(
            country=country,
            city=data['city'].lower().strip(),
            location_key=data['location_key'].lower().strip(),
            **values,
            updated_by=request.user,
        )
        return Response(_serialize_benchmark(b), status=status.HTTP_201_CREATED)


class BenchmarkDetailView(APIView):
    """
    PATCH  /audit/benchmarks/<id>/  — update a benchmark (admin only)
    DELETE /audit/benchmarks/<id>/  — delete a benchmark (admin only)
    """
    permission_classes = [IsAdmin]

    _UPDATABLE = ('price_per_unit_min', 'price_per_unit_max', 'size_unit', 'currency',
                  'yield_pct', 'appr_pct', 'liq_months', 'approved', 'is_active')

    @API.benchmark_update
    def patch(self, request, benchmark_id):
        b = get_object_or_404(AuditBenchmark, id=benchmark_id)
        merged = {f: getattr(b, f) for f in self._UPDATABLE}
        merged.update({f: request.data[f] for f in self._UPDATABLE if f in request.data})
        for field, value in _checked(merged).items():                     # FBG-133: whole row checked
            setattr(b, field, value)
        b.updated_by = request.user
        b.save()
        return Response(_serialize_benchmark(b))

    @API.benchmark_delete
    def delete(self, request, benchmark_id):
        b = get_object_or_404(AuditBenchmark, id=benchmark_id)
        b.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
