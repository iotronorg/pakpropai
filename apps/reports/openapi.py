"""
OpenAPI descriptions of the report endpoints (T-1091, KI-037).

The views are plain ``APIView``s that answer with hand-built dicts; these
describe them for the schema only. Keep them in step with ``views.py``.
"""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description='Refused; `detail` and `error_info` (ADR-017)')
PERIOD = OpenApiParameter('period', str, enum=['weekly', 'monthly'],
                          description='Adds `trend`: 8 weeks or 6 months, in the viewer\'s time zone')


def counts(**kw):
    return s.DictField(child=s.IntegerField(), help_text='value → count', **kw)


def trend(name, **kw):
    return inline_serializer(name, {'period': s.CharField(), 'count': s.IntegerField()}, many=True, **kw)


REPORT = {
    'id': s.UUIDField(), 'report_type': s.CharField(), 'status': s.CharField(),
    'file_url': s.URLField(allow_null=True), 'created_at': s.DateTimeField(),
    'ready_at': s.DateTimeField(allow_null=True),
}

generate = extend_schema(
    request=inline_serializer('ReportGenerateRequest', {
        'report_type': s.CharField(), 'property_id': s.UUIDField(required=False,
                                                                 help_text='Required for property_analysis'),
        # FBG-130: the inputs the report builders read (stored as the report's input)
        'monthly_income': s.IntegerField(required=False, min_value=0, help_text='loan_eligibility'),
        'existing_emis': s.IntegerField(required=False, min_value=0, help_text='loan_eligibility'),
        'property_value': s.IntegerField(required=False, min_value=0,
                                         help_text='loan_eligibility, tax_advisory; default: the property price'),
        'ownership_type': s.ChoiceField(['filer', 'non_filer'], required=False, help_text='tax_advisory'),
        'holding_years': s.IntegerField(required=False, min_value=0, help_text='tax_advisory'),
        'purchase_price': s.IntegerField(required=False, min_value=0, help_text='tax_advisory (capital gains)'),
        # FBG-142: the CSV export filters (FBG-023)
        'status': s.CharField(required=False, help_text='leads_csv: a lead status; listings_csv: a listing status'),
        'created_after': s.CharField(required=False, help_text='leads_csv: ISO 8601 day or date-time'),
        'created_before': s.CharField(required=False, help_text='leads_csv: ISO 8601 day or date-time')},
        help_text='Other keys are passed to the report as its input'),
    responses={202: inline_serializer('ReportQueued', {
        'id': s.UUIDField(), 'report_type': s.CharField(), 'status': s.CharField(), 'created_at': s.DateTimeField(),
        'download': s.CharField(required=False, help_text='CSV exports only: the address that streams the file')}),
        400: ERROR, 403: ERROR, 404: ERROR, 429: ERROR},
    description='AI reports: 5 an hour (`report_generate`). FBG-143: CSV exports (`leads_csv`, `listings_csv`) '
                'have their own limit (`report_export`, default 30 an hour) and bad filters are refused here '
                'with field errors (400), never in the download.')
status_ = extend_schema(responses={200: inline_serializer('ReportState', {**REPORT}), 403: ERROR, 404: ERROR})
download = extend_schema(responses={302: OpenApiResponse(description='Redirect to the PDF'), 403: ERROR, 404: ERROR,
                                    409: OpenApiResponse(description='Not ready yet')})
mine = extend_schema(
    parameters=[OpenApiParameter('organization', str, description='FBG-142: only reports made in this '
                                                                  'organization (UUID), or `none`')],
    responses={200: inline_serializer('ReportHistoryItem', {
        **REPORT,
        'organization_id': s.UUIDField(allow_null=True, help_text='FBG-142: the organization it was made in'),
        'download': s.CharField(allow_null=True, help_text='CSV exports: the address that streams the file')},
        many=True), 400: ERROR},
    description='The caller\'s 50 most recent.')
my_stats = extend_schema(parameters=[PERIOD], responses={200: inline_serializer('AgentPersonalStats', {
    'organization_id': s.UUIDField(allow_null=True, help_text='FBG-135: with X-Organization-ID, leads and listings '
                                   'count only that organization; null: every organization'),
    'total_leads': s.IntegerField(), 'closed_leads': s.IntegerField(help_text='Closed either way: won or lost'),
    'won_leads': s.IntegerField(help_text='In a pipeline stage of kind won'), 'hot_leads': s.IntegerField(),
    'avg_score': s.FloatField(), 'by_status': counts(), 'by_source': counts(), 'total_listings': s.IntegerField(),
    'closed_deals': s.IntegerField(help_text='Agent profile, every organization'),
    'rating': s.FloatField(help_text='Agent profile, every organization'), 'is_verified': s.BooleanField(),
    'avg_response_time_hours': s.FloatField(allow_null=True), 'trend': trend('AgentStatsTrend', required=False)}),
    404: ERROR})
leads = extend_schema(parameters=[PERIOD], responses=inline_serializer('LeadReport', {
    'total': s.IntegerField(), 'avg_score': s.FloatField(), 'hot_leads': s.IntegerField(), 'by_status': counts(),
    'by_intent': counts(), 'by_source': counts(), 'trend': trend('LeadReportTrend', required=False)}))
agents = extend_schema(responses=inline_serializer('AgentReport', {
    'count': s.IntegerField(), 'results': inline_serializer('AgentReportRow', {
        'id': s.IntegerField(), 'name': s.CharField(), 'phone': s.CharField(), 'is_verified': s.BooleanField(),
        'total_leads': s.IntegerField(), 'closed_leads': s.IntegerField(help_text='Leads qualified by the assistant'),
        'won_leads': s.IntegerField(help_text='Leads in a won stage; conversion is won ÷ total (never lost)'),
        'closed_deals': s.IntegerField(), 'rating': s.FloatField(), 'primary_city': s.CharField(allow_blank=True)},
        many=True)}))
properties = extend_schema(parameters=[PERIOD], responses=inline_serializer('PropertyReport', {
    'total': s.IntegerField(), 'avg_ai_score': s.FloatField(), 'installment_available': s.IntegerField(),
    'by_type': counts(), 'by_legal_status': counts(), 'by_risk_level': counts(), 'by_city': counts(),
    'trend': trend('PropertyReportTrend', required=False)}))
deals = extend_schema(responses=inline_serializer('DealReport', {
    'total_locks': s.IntegerField(), 'completed': s.IntegerField(), 'expired': s.IntegerField(),
    'disputed': s.IntegerField(), 'avg_confirm_hours': s.FloatField(allow_null=True), 'by_status': counts(),
    'by_gateway': counts()}))
_MIXED = 'Sum over every currency without conversion — use `by_currency`'
revenue = extend_schema(parameters=[PERIOD], responses=inline_serializer('RevenueReport', {
    'deals': inline_serializer('RevenueDeals', {
        'by_currency': s.DictField(child=inline_serializer('RevenueDealsCurrency', {         # FBG-130
            'total': s.IntegerField(), 'avg': s.IntegerField(), 'count': s.IntegerField()}),
            help_text='ISO 4217 code → token amounts of locked and released deals'),
        **{n: s.IntegerField() for n in ('total', 'locked', 'released', 'expired', 'cancelled')},
        'total_token_amount': s.IntegerField(help_text=_MIXED),
        'avg_token_amount': s.IntegerField(help_text=_MIXED),
        'by_gateway': counts(), 'by_channel': counts(), 'trend': trend('RevenueDealsTrend', required=False)}),
    'payments': inline_serializer('RevenuePayments', {
        'by_currency': s.DictField(child=inline_serializer('RevenuePaymentsCurrency', {
            'total': s.IntegerField(), 'count': s.IntegerField()}),
            help_text='ISO 4217 code → completed payments'),
        'total_completed_amount': s.IntegerField(help_text=_MIXED), 'by_gateway': counts(),
        'trend': trend('RevenuePaymentsTrend', required=False)})}))
bot = extend_schema(
    parameters=[PERIOD,
                OpenApiParameter('org', str, description='Platform admins only: one organization (UUID)'),
                OpenApiParameter('from', str, description='FBG-141: first local day of `period`, YYYY-MM-DD '
                                                          '(default: 30 days before `to`)'),
                OpenApiParameter('to', str, description='Last local day, YYYY-MM-DD (default: today)')],
    description='Platform report admins: the platform, or `org`. Report readers of an organization '
                '(owner, admins, managers, viewer): their active organization only (FBG-141).',
    responses={200: inline_serializer('BotReport', {
        'organization_id': s.UUIDField(allow_null=True, help_text='null: the whole platform'),
        **{n: s.IntegerField() for n in ('total_messages', 'inbound', 'outbound', 'total_sessions',
                                         'active_users_7d', 'active_users_30d')},
        'by_message_type': counts(), 'daily_trend': trend('BotDailyTrend', help_text='Last 14 days'),
        'trend': trend('BotReportTrend', required=False),
        'period': inline_serializer('BotReportPeriod', {
            'from': s.DateField(), 'to': s.DateField(),
            **{n: s.IntegerField() for n in ('messages', 'inbound', 'outbound')},
            'conversations': s.IntegerField(help_text='WhatsApp chats with a message in the period'),
            'handoffs_requested': s.IntegerField(help_text='Times a client asked for a person (or the '
                                                           'assistant handed over); counted from 2026-12-10'),
            'taken_over': s.IntegerField(help_text='Times a team member took a chat over from the assistant'),
            'daily': inline_serializer('BotReportDay', {
                'date': s.DateField(), 'messages': s.IntegerField(), 'conversations': s.IntegerField()},
                many=True, help_text='Every day of the period, zeros included')})}),
        400: ERROR, 403: ERROR, 404: ERROR})
monthly = extend_schema(
    parameters=[OpenApiParameter('org', str, description='Platform admins only: one organization (UUID)')],
    responses={200: inline_serializer('MonthlyReportItem', {
        'id': s.UUIDField(), 'organization': s.UUIDField(), 'period_start': s.DateField(), 'period_end': s.DateField(),
        'status': s.CharField(), 'pdf_url': s.URLField(allow_null=True), 'created_at': s.DateTimeField(),
        'ready_at': s.DateTimeField(allow_null=True)}, many=True), 400: ERROR, 403: ERROR},
    description='The 24 most recent; an organization admin sees their own.')

# ── BI analytics (bi_views.py) ───────────────────────────────────────────────

BI_ORG = OpenApiParameter('org', str, description='Required for platform admins: the organization (UUID)')
BI_REFUSED = {400: ERROR, 403: ERROR, 404: ERROR}
funnel = extend_schema(
    parameters=[BI_ORG,
                OpenApiParameter('from', str, description='FBG-137: first local day of `period`, YYYY-MM-DD '
                                                          '(default: 30 days before `to`)'),
                OpenApiParameter('to', str, description='Last local day, YYYY-MM-DD (default: today)')],
    responses={200: inline_serializer('SalesFunnel', {
        'stages': inline_serializer('SalesFunnelStage', {
            'stage': s.CharField(help_text='Discover, Qualify, Verify, Connect, Negotiate, Transact'),
            'count': s.IntegerField(), 'conversion': s.FloatField(help_text='Percent of Discover')}, many=True,
            help_text='All time, not nested (legacy; cached 5 minutes)'),
        'total_leads': s.IntegerField(), 'overall_conversion': s.FloatField(),
        'period': inline_serializer('SalesFunnelPeriod', {
            'from': s.DateField(), 'to': s.DateField(),
            'steps': inline_serializer('SalesFunnelStep', {
                'key': s.ChoiceField(['leads', 'qualified', 'viewing', 'offer', 'won']),
                'count': s.IntegerField(help_text='Leads created in the period that reached this step or a later one'),
                'pct_of_previous': s.FloatField(), 'pct_of_first': s.FloatField()}, many=True)},
            help_text='FBG-137: leads created in the period; each step is a part of the one before')}),
        **BI_REFUSED})
wa_tokens = extend_schema(parameters=[BI_ORG], responses={200: inline_serializer('WaTokenUsage', {
    'monthly': inline_serializer('WaTokenMonth', {'period': s.CharField(help_text='YYYY-MM'),
                                                  'tokens': s.IntegerField()}, many=True),
    'current_period': s.CharField(), 'current_month': s.IntegerField(), 'total_6m': s.IntegerField()}),
    **BI_REFUSED}, description='The last six calendar months, oldest first, each once.')
speed_leaderboard = extend_schema(
    parameters=[BI_ORG, OpenApiParameter('top_n', int, description='1–50, default 10'),
                OpenApiParameter('refresh', str, enum=['1'], description='Recompute instead of the cached ranking'),
                OpenApiParameter('from', str, description='FBG-135: first local day, YYYY-MM-DD; with `to`, '
                                                          'ranks over leads created in the period (not cached)'),
                OpenApiParameter('to', str, description='Last local day, YYYY-MM-DD (default: today)')],
    responses={200: inline_serializer('AgentSpeedRow', {
        'rank': s.IntegerField(), 'agent_id': s.IntegerField(), 'name': s.CharField(),
        'avg_response_time_hours': s.FloatField(allow_null=True), 'closed_deals': s.IntegerField(),
        'rating': s.FloatField()}, many=True), **BI_REFUSED},
    description='Active members of the organization ranked by response speed over its leads (all time unless '
                '`from`/`to` are given).')


# ── FBG-135: typed answers of the performance reports (``performance.report``, ``listing_performance.report``) ──

def _perf_enquiries(name):
    return inline_serializer(name, {
        'received': s.IntegerField(), 'answered': s.IntegerField(), 'unanswered': s.IntegerField(),
        'median_first_reply_minutes': s.FloatField(allow_null=True),
        'answered_within_1h_pct': s.FloatField(allow_null=True)})


def _perf_viewings(name):
    return inline_serializer(name, {
        **{n: s.IntegerField() for n in ('scheduled', 'completed', 'no_show', 'cancelled', 'feedback_count')},
        'no_show_pct': s.FloatField(allow_null=True), 'feedback_avg': s.FloatField(allow_null=True)})


def _perf_leads(name):
    return inline_serializer(name, {
        'assigned': s.IntegerField(), 'qualified': s.IntegerField(),
        'closed': s.IntegerField(help_text='Closed either way: won or lost'),
        'won': s.IntegerField(help_text='In a pipeline stage of kind won'),
        'conversion_pct': s.FloatField(allow_null=True, help_text='won ÷ assigned; lost leads never count')})


agent_performance = inline_serializer('AgentPerformanceReport', {
    'organization': s.UUIDField(), 'from': s.DateField(), 'to': s.DateField(),
    'timezone': s.CharField(help_text='IANA zone the local days are in'),
    'agents': inline_serializer('AgentPerformanceRow', {
        'agent_id': s.IntegerField(), 'name': s.CharField(),
        'enquiries': _perf_enquiries('AgentPerformanceEnquiries'),
        'viewings': _perf_viewings('AgentPerformanceViewings'),
        'leads': _perf_leads('AgentPerformanceLeads')}, many=True),
    'totals': inline_serializer('AgentPerformanceTotals', {
        'enquiries': _perf_enquiries('AgentPerformanceTotalEnquiries'),
        'viewings': _perf_viewings('AgentPerformanceTotalViewings'),
        'leads': _perf_leads('AgentPerformanceTotalLeads')}, help_text='Over the rows shown'),
    'interval': s.ChoiceField(['day', 'week', 'month'], required=False),
    'series': inline_serializer('AgentPerformancePoint', {
        'period': s.DateField(help_text='First local day of the bucket (weeks start Monday); the first and '
                                        'last buckets may be cut by `from`/`to`'),
        **{n: s.IntegerField() for n in ('enquiries', 'viewings_scheduled', 'viewings_completed',
                                         'leads_assigned', 'leads_closed', 'leads_won')}},
        many=True, required=False, help_text='With `interval`: every bucket of the period, zeros included'),
})

_LISTING_COUNTS = ('impressions', 'detail_views', 'saves', 'enquiries')


def _listing_rates():
    return {**{n: s.IntegerField() for n in _LISTING_COUNTS},
            **{n: s.FloatField(allow_null=True) for n in ('view_rate_pct', 'save_rate_pct', 'enquiry_rate_pct')}}


listing_performance = inline_serializer('ListingPerformanceReport', {
    'from': s.DateField(), 'to': s.DateField(), 'timezone': s.CharField(),
    'count': s.IntegerField(), 'limit': s.IntegerField(), 'offset': s.IntegerField(), 'sort': s.CharField(),
    'listings': inline_serializer('ListingPerformanceRow', {
        'listing_id': s.UUIDField(), 'ref_no': s.CharField(allow_blank=True), 'title': s.CharField(),
        'status': s.CharField(), **_listing_rates()}, many=True),
    'totals': inline_serializer('ListingPerformanceTotals', _listing_rates()),
    'daily': inline_serializer('ListingPerformanceDay', {
        'day': s.DateField(), **{n: s.IntegerField() for n in _LISTING_COUNTS}},
        many=True, required=False, help_text='With `listing`: one row per local day'),
})
