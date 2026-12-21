"""
Investment calculator API (T-4010, FR-INV-001…004, ADR-065).

    POST /api/v1/investment/calculate/    figures with formulas and sourced assumptions   (anyone)
    POST /api/v1/investment/commentary/   the same plus labelled AI commentary
                                          (signed in; flag ``feature_investment_commentary``)

Body (all optional except a price or a listing): ``listing`` (id, reference or
slug of a public listing, or one you manage), ``price``, ``currency``, ``country``,
``monthly_rent``, ``vacancy_pct``, ``maintenance_pct``, ``management_pct``,
``other_annual_costs``, ``purchase_costs``, ``annual_property_tax``,
``down_payment_pct``, ``interest_rate_pct``, ``tenure_years``, ``holding_years``,
``appreciation_pct`` (up to 3 yearly rates, the user's own scenarios).
"""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.ai.lang import AI_UNAVAILABLE_CODES, WEB_LANGUAGE_CHOICES
from apps.core.permissions import FeatureEnabled, get_user_org

from . import investment as I

FLAG = 'feature_investment_commentary'


class CommentaryThrottle(UserRateThrottle):
    scope = 'investment_commentary'          # each call is a paid model call


# ── FBG-151: typed body and answer ────────────────────────────────────────────

_NUM = dict(required=False, allow_null=True)


class InvestmentRequestSerializer(serializers.Serializer):
    listing = serializers.CharField(required=False, help_text='Id, reference or slug of a public listing, or one '
                                                              'you manage; fills price, currency, country and rent')
    price = serializers.DecimalField(max_digits=16, decimal_places=2, **_NUM)
    currency = serializers.CharField(required=False, max_length=3)
    country = serializers.CharField(required=False, max_length=2)
    monthly_rent = serializers.DecimalField(max_digits=14, decimal_places=2, **_NUM)
    vacancy_pct = serializers.DecimalField(max_digits=5, decimal_places=2, **_NUM, help_text='0–100')
    maintenance_pct = serializers.DecimalField(max_digits=5, decimal_places=2, **_NUM, help_text='0–100')
    management_pct = serializers.DecimalField(max_digits=5, decimal_places=2, **_NUM, help_text='0–100')
    other_annual_costs = serializers.DecimalField(max_digits=14, decimal_places=2, **_NUM)
    purchase_costs = serializers.DecimalField(max_digits=14, decimal_places=2, **_NUM,
                                              help_text='Default: the market calculator\'s estimate')
    annual_property_tax = serializers.DecimalField(max_digits=14, decimal_places=2, **_NUM)
    down_payment_pct = serializers.DecimalField(max_digits=5, decimal_places=2, **_NUM,
                                                help_text='Below 100 means a loan: give the rate and tenure')
    interest_rate_pct = serializers.DecimalField(max_digits=5, decimal_places=2, **_NUM, help_text='0–50')
    tenure_years = serializers.IntegerField(**_NUM, help_text='1–40')
    holding_years = serializers.IntegerField(**_NUM, help_text='1–40, default 5')
    appreciation_pct = serializers.ListField(child=serializers.DecimalField(max_digits=5, decimal_places=2),
                                             required=False, max_length=3,
                                             help_text='Up to 3 yearly rates, −50 to 50 (a fall is negative)')
    lang = serializers.ChoiceField(WEB_LANGUAGE_CHOICES, required=False,
                                   help_text='commentary/ only: the language of the paragraphs (default en)')


class _Figure(serializers.Serializer):
    name = serializers.CharField(help_text='Stable key; translate by it')
    value = serializers.FloatField()
    unit = serializers.ChoiceField(['money', 'pct'])
    formula = serializers.CharField(help_text='English')


class _Scenario(serializers.Serializer):
    appreciation_pct = serializers.FloatField()
    holding_years = serializers.IntegerField()
    value_at_end = serializers.IntegerField()
    loan_balance_at_end = serializers.IntegerField()
    cash_flow_total = serializers.IntegerField(help_text='FBG-150: loan payments only while the loan runs')
    price_change = serializers.IntegerField()
    principal_repaid = serializers.IntegerField(help_text='FBG-150: loan − loan_balance_at_end')
    purchase_costs = serializers.IntegerField()
    total_return = serializers.IntegerField(help_text='cash_flow_total + price_change + principal_repaid − '
                                                      'purchase_costs (FBG-150)')
    roi_pct = serializers.FloatField(help_text='total_return ÷ cash_invested × 100')
    formula = serializers.CharField()
    source = serializers.CharField()


class _Assumption(serializers.Serializer):
    name = serializers.CharField()
    value = serializers.JSONField()
    source = serializers.ChoiceField(['user', 'listing', 'platform_median', 'market_calculator', 'platform_default'])
    detail = serializers.JSONField(required=False, help_text='platform_median: {median, n, p25, p75, as_of, '
                                                             'filters}; a note has `note_code`')


class _Coded(serializers.Serializer):
    code = serializers.ChoiceField(I.NOTE_CODES)
    values = serializers.JSONField()


class InvestmentResultSerializer(serializers.Serializer):
    currency = serializers.CharField()
    country = serializers.CharField()
    price = serializers.IntegerField()
    listing_id = serializers.UUIDField(allow_null=True)
    figures = _Figure(many=True)
    scenarios = _Scenario(many=True)
    assumptions = _Assumption(many=True)
    notes = serializers.ListField(child=serializers.CharField(), help_text='English')
    note_codes = _Coded(many=True, help_text='FBG-151: `notes` as codes, same order')
    disclaimer = serializers.CharField(help_text='English')
    disclaimer_code = serializers.CharField(help_text='FBG-151: investment.disclaimer')


class _Commentary(serializers.Serializer):
    label = serializers.CharField(help_text='English')
    label_code = serializers.CharField()
    language = serializers.ChoiceField(WEB_LANGUAGE_CHOICES)
    paragraphs = serializers.ListField(child=serializers.CharField())
    left_out = serializers.ListField(child=serializers.JSONField())


class InvestmentCommentarySerializer(InvestmentResultSerializer):
    commentary = _Commentary(allow_null=True)
    code = serializers.ChoiceField(AI_UNAVAILABLE_CODES, required=False, help_text='503 only')


def _listing(request, ref):
    from .lifecycle import can_manage
    from .models import Property
    from .public_listings import lookup
    p = lookup(str(ref))
    if p is None and request.user.is_authenticated:
        import uuid
        try:
            own = Property.objects.filter(pk=uuid.UUID(str(ref))).first()
        except ValueError:
            own = None
        p = own if own is not None and can_manage(request.user, own) else None
    if p is None:
        raise exceptions.NotFound('Listing not found.')
    return p


def _calculate(request) -> dict:
    data = request.data if isinstance(request.data, dict) else None
    if data is None:
        raise exceptions.ValidationError({'detail': 'Send a JSON object.'})
    listing = _listing(request, data['listing']) if data.get('listing') else None
    try:
        return I.calculate(data, listing=listing)
    except I.InvestmentError as exc:
        raise exceptions.ValidationError({exc.field: str(exc)}) from None


class CalculateView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'investment'

    @extend_schema(operation_id='investment_calculate', request=InvestmentRequestSerializer,
                   responses={200: InvestmentResultSerializer,
                              400: OpenApiResponse(description='Invalid or missing input'),
                              404: OpenApiResponse(description='Listing not found')})
    def post(self, request):
        return Response(_calculate(request))


class CommentaryView(APIView):
    permission_classes = [IsAuthenticated, FeatureEnabled(FLAG)]
    throttle_classes = [CommentaryThrottle]

    @extend_schema(operation_id='investment_commentary', request=InvestmentRequestSerializer,
                   parameters=[OpenApiParameter('lang', str, enum=['en', 'ur', 'ar'],
                                                description='FBG-151: language of the paragraphs (or `lang` in '
                                                            'the body); default en')],
                   responses={200: InvestmentCommentarySerializer,
                              400: OpenApiResponse(description='Invalid or missing input'),
                              403: OpenApiResponse(description='Feature off'),
                              503: OpenApiResponse(InvestmentCommentarySerializer,
                                                   description='No model available: `commentary` null')})
    def post(self, request):
        from apps.ai.investment_commentary import commentary
        from apps.ai.lang import web_language
        from apps.ai.llm import AIStopped, LLMUnavailable
        body = request.data if isinstance(request.data, dict) else {}
        lang = web_language(request.query_params.get('lang') or body.get('lang'))
        result = _calculate(request)
        try:
            text = commentary(result, user=request.user, lang=lang, organization=get_user_org(request.user))
        except LLMUnavailable as exc:
            stopped = isinstance(exc, AIStopped)
            return Response({**result, 'commentary': None,
                             'detail': 'The assistant is paused.' if stopped else 'Commentary is unavailable; try later.',
                             'code': 'ai.stopped' if stopped else 'ai.unavailable'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({**result, 'commentary': text})
