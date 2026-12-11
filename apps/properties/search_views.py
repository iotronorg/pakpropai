"""``POST /api/v1/search/`` (T-2030): public listing search over ``SearchCriteria``."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.core.throttles import PropertySearchThrottle

from . import analytics as A
from . import criteria as C
from . import listing_search as S
from apps.ai.lang import WEB_LANGUAGE_CHOICES


class ListingSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    ref_no = serializers.CharField()
    title = serializers.CharField()
    city = serializers.CharField()
    location = serializers.CharField()
    price = serializers.IntegerField(allow_null=True)
    currency = serializers.CharField()
    price_type = serializers.CharField()
    purpose = serializers.CharField()
    category = serializers.CharField(allow_null=True)
    subtype = serializers.CharField(allow_null=True)
    size = serializers.CharField(allow_blank=True)
    size_value = serializers.FloatField(allow_null=True, help_text='FBG-146: the size as entered, in `size_unit`')
    size_unit = serializers.CharField(allow_null=True, help_text='FBG-146: sqft, sqm, marla, kanal, …')
    bedrooms = serializers.IntegerField(allow_null=True)
    bathrooms = serializers.IntegerField(allow_null=True)
    verified = serializers.BooleanField()


class PublicImageSerializer(serializers.Serializer):
    url = serializers.CharField()
    thumbnail_url = serializers.CharField()
    alt_text = serializers.CharField(allow_blank=True)
    width = serializers.IntegerField(allow_null=True)
    height = serializers.IntegerField(allow_null=True)


class LicencesSerializer(serializers.Serializer):
    permit = serializers.CharField(allow_null=True, help_text='AE: RERA / Trakheesi permit number')
    agent_brn = serializers.CharField(allow_null=True, help_text="AE: the agent's Broker Registration Number")
    agency_orn = serializers.CharField(allow_null=True, help_text="AE: the agency's Office Registration Number")


class ListerSerializer(serializers.Serializer):
    type = serializers.CharField()
    name = serializers.CharField(allow_null=True)
    slug = serializers.CharField(allow_null=True)
    licences = LicencesSerializer(allow_null=True, help_text='Licence numbers in markets that require them (T-5014)')


class SearchListingSerializer(ListingSummarySerializer):
    """FBG-148: a hit's listing with its public address, cover photo and lister."""
    slug = serializers.CharField()
    image = PublicImageSerializer(allow_null=True)
    lister = ListerSerializer()


REASON_CODES = ('within_budget', 'near_budget_top', 'distance', 'in_area', 'area_from_text', 'bedrooms', 'size_fits',
                'amenity_listed', 'amenity_missing', 'listed_recently', 'listed_long_ago', 'documents_verified',
                'legal_disputed', 'documents_unverified', 'under_offer', 'price_on_request')


class CodedReasonSerializer(serializers.Serializer):
    """FBG-148: one reason or trade-off as a code with its values, for the reader's language."""
    code = serializers.ChoiceField(choices=REASON_CODES)
    values = serializers.JSONField(help_text='within_budget {price, currency, price_type} · distance {km} · '
                                             'in_area {location, city} · bedrooms {bedrooms, asked} · '
                                             'size_fits {size_value, size_unit} · amenity_* {amenity} · '
                                             'listed_* {days} · others {}')


class ListingCopySerializer(serializers.Serializer):
    """Another listing of what looks like the same property (T-4051, ADR-070)."""
    id = serializers.UUIDField()
    ref_no = serializers.CharField()
    slug = serializers.CharField()
    price = serializers.IntegerField(allow_null=True)
    currency = serializers.CharField()
    price_type = serializers.CharField()
    lister_type = serializers.CharField()
    lister_name = serializers.CharField(allow_null=True)
    verified = serializers.BooleanField()


class SearchHitSerializer(serializers.Serializer):
    listing = SearchListingSerializer()
    match_score = serializers.IntegerField()
    reasons = serializers.ListField(child=serializers.CharField())
    tradeoffs = serializers.ListField(child=serializers.CharField())
    reason_codes = CodedReasonSerializer(many=True, help_text='FBG-148: `reasons` as codes with values, same order')
    tradeoff_codes = CodedReasonSerializer(many=True, help_text='FBG-148: `tradeoffs` as codes with values')
    sponsored = serializers.BooleanField()
    also_listed = ListingCopySerializer(many=True)
    also_listed_count = serializers.IntegerField()


class SearchResponseSerializer(serializers.Serializer):
    results = SearchHitSerializer(many=True)
    total = serializers.IntegerField()
    facets = serializers.JSONField(allow_null=True)
    relaxations = serializers.JSONField()
    next_cursor = serializers.CharField(allow_null=True)
    criteria_echo = serializers.JSONField()
    assumed = serializers.ListField(child=serializers.CharField())
    ranking_version = serializers.CharField()
    sort = serializers.CharField(help_text='The sort applied: a relevance search with no criteria besides the '
                                           'market is shown newest first (KI-134)')


class SearchView(APIView):
    """
    Search visible listings. The body is ``SearchCriteria`` plus ``sort``,
    ``cursor``, ``limit`` (1–50) and ``facets``. 422 ``location.ambiguous`` lists
    candidates; send the chosen ``location.location_ids``. Listings of one duplicate
    cluster are shown once with the other copies in ``also_listed``; send
    ``collapse_duplicates: false`` for every listing.
    """
    permission_classes = [AllowAny]
    throttle_classes = [PropertySearchThrottle]      # anonymous callers are counted by IP

    @extend_schema(request=OpenApiTypes.OBJECT, responses={
        200: SearchResponseSerializer, 400: OpenApiResponse(description='Field errors'),
        422: OpenApiResponse(description='Ambiguous location')})
    def post(self, request):
        if not isinstance(request.data, dict):
            raise exceptions.ValidationError({'criteria': ['Must be an object.']})
        body = {k: request.data[k] for k in request.data}
        sort, cursor = body.pop('sort', 'relevance'), body.pop('cursor', '') or ''
        limit, facets = body.pop('limit', 20), body.pop('facets', False)
        collapse = body.pop('collapse_duplicates', None)
        errors = {}
        if sort not in S.SORTS:
            errors['sort'] = [f'One of {", ".join(S.SORTS)}.']
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= S.MAX_LIMIT:
            errors['limit'] = [f'1 to {S.MAX_LIMIT}.']
        if not isinstance(cursor, str):
            errors['cursor'] = ['Must be a string.']
        if not isinstance(facets, bool):
            errors['facets'] = ['Must be true or false.']
        if collapse is not None and not isinstance(collapse, bool):
            errors['collapse_duplicates'] = ['Must be true or false.']
        if errors:
            raise exceptions.ValidationError(errors)
        try:
            crit, assumed = C.prepare(C.parse(body))
            found = S.execute(crit, sort=sort, limit=limit, cursor=cursor, with_facets=facets,
                              collapse_duplicates=collapse)
        except C.CriteriaInvalid as exc:
            raise exceptions.ValidationError(exc.errors) from exc
        except S.CursorInvalid as exc:
            raise exceptions.ValidationError({'cursor': [str(exc)]}) from exc
        except C.LocationAmbiguous as exc:
            return Response({'detail': f'Several places are called "{exc.text}".', 'code': 'location.ambiguous',
                             'candidates': exc.candidates}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        from django.db.models import prefetch_related_objects

        from . import public_listings as P
        listings = [h.listing for h in found.hits]
        prefetch_related_objects(listings, P.safe_images())
        A.shown(request, listings)
        return Response(SearchResponseSerializer({
            'results': [{'listing': {**P.card(h.listing, request), 'lister': P._lister(h.listing)},
                         'match_score': h.score, 'reasons': h.reasons, 'tradeoffs': h.tradeoffs,
                         'reason_codes': h.reason_codes, 'tradeoff_codes': h.tradeoff_codes,
                         'sponsored': False, 'also_listed': h.also_listed,
                         'also_listed_count': h.also_listed_count} for h in found.hits],
            'total': found.total, 'facets': found.facets, 'relaxations': found.relaxations,
            'next_cursor': found.next_cursor, 'criteria_echo': crit.model_dump(mode='json', exclude_defaults=True),
            'assumed': assumed, 'ranking_version': found.ranking_version, 'sort': found.sort}).data)


# ── FBG-147: words → criteria ─────────────────────────────────────────────────

class SearchParseThrottle(UserRateThrottle):
    scope = 'search_parse'                   # each call is a paid model call


class SearchParseRequestSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=1000)
    market = serializers.CharField(max_length=2, required=False, help_text='Default: the active organization\'s')
    language = serializers.ChoiceField(WEB_LANGUAGE_CHOICES, required=False,
                                       help_text='The reader\'s language (the text may be in any of these, or '
                                                 'Roman Urdu); the answer has no sentences to translate')


class _Unsupported(serializers.Serializer):
    text = serializers.CharField()
    reason = serializers.ChoiceField(['subjective_or_protected', 'no_data'])


class _Ambiguous(serializers.Serializer):
    text = serializers.CharField()
    candidates = serializers.JSONField(help_text='As the 422 of search/: send the chosen location_ids')


class SearchParseSerializer(serializers.Serializer):
    criteria = serializers.JSONField(help_text='SearchCriteria, ready for POST search/ (send it back as the body)')
    assumed = serializers.ListField(child=serializers.CharField(), help_text='Fields filled by default '
                                                                             '(price.currency, …)')
    missing_required = serializers.ListField(child=serializers.CharField())
    not_understood = serializers.ListField(child=serializers.CharField(), help_text='Parts of the text that '
                                                                                   'went into no field')
    unsupported = _Unsupported(many=True, help_text='Wishes the platform cannot judge or has no data for')
    ambiguous_location = _Ambiguous(allow_null=True, help_text='The place matched several; it was left out')
    left_out_fields = serializers.ListField(child=serializers.CharField(), help_text='Fields read from the text '
                                                                                    'but not valid, left out')


class SearchParseView(APIView):
    """
    ``POST /search/parse/`` (FBG-147): a client's wish in one sentence → ``SearchCriteria`` for
    ``POST search/``. Signed in; nothing is searched or stored. 503 ``ai.stopped``/``ai.unavailable``
    when no model can answer.
    """
    permission_classes = [IsAuthenticated]
    throttle_classes = [SearchParseThrottle]

    @extend_schema(operation_id='search_parse', request=SearchParseRequestSerializer, responses={
        200: SearchParseSerializer, 400: OpenApiResponse(description='Field errors'),
        429: OpenApiResponse(description='Too many'), 503: OpenApiResponse(description='No model available')})
    def post(self, request):
        from apps.ai.llm import AIStopped, LLMUnavailable
        from apps.ai.search_parse import parse
        from apps.core.scope import membership_context
        from apps.markets.services import market_code_for_country, org_country
        body = SearchParseRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        org = membership_context(request.user)[0]
        market = ((body.validated_data.get('market') or '').upper()
                  or market_code_for_country(org_country(org)) or org_country(org))
        try:
            return Response(SearchParseSerializer(parse(body.validated_data['text'], market=market,
                                                        user=request.user, organization=org)).data)
        except LLMUnavailable as exc:
            stopped = isinstance(exc, AIStopped)
            return Response({'detail': 'The assistant is paused.' if stopped else 'Reading the text is '
                             'unavailable; try later.', 'code': 'ai.stopped' if stopped else 'ai.unavailable'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
