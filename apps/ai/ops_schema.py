"""
Response shapes of the AI ops console (FBG-112), for the OpenAPI schema only. The answers are built
in ``ops.py`` and ``ops_views.py``; keep these in step. Money and prices are JSON numbers (the views
answer with ``Decimal`` values, which the JSON renderer writes as numbers).

``inline_serializer`` empties the dict it is given (DRF's metaclass pops the fields), so a shared
dict is always passed as a copy (``{**D}``).
"""
from drf_spectacular.utils import inline_serializer
from rest_framework import serializers as s

def _counts():
    """A new field each time: one instance used for several keys of a serializer keeps only the last (FBG-125)."""
    return s.DictField(child=s.IntegerField(), help_text='Value → number of turns (top 20)')
_PERIOD = {'from': s.DateField(), 'to': s.DateField()}

PRICE = {'currency': s.CharField(), 'effective_from': s.DateField(), 'input_per_mtok': s.FloatField(),
         'cached_per_mtok': s.FloatField(allow_null=True), 'output_per_mtok': s.FloatField()}

overview = inline_serializer('AIOpsOverview', {
    **_PERIOD,
    'turns': s.IntegerField(), 'model_turns': s.IntegerField(), 'tokens_in': s.IntegerField(),
    'tokens_out': s.IntegerField(), 'fallback_turns': s.IntegerField(), 'failed_turns': s.IntegerField(),
    'unpriced_turns': s.IntegerField(),
    **{key: _counts() for key in ('by_route', 'by_model', 'by_prompt', 'grounding', 'errors')},
    'latency_ms': inline_serializer('AIOpsLatency', {'p50': s.IntegerField(allow_null=True),
                                                     'p95': s.IntegerField(allow_null=True),
                                                     'max': s.IntegerField(allow_null=True)}),
    'cost': inline_serializer('AIOpsCost', {'currency': s.CharField(), 'total': s.FloatField()}, many=True),
    'active_kill_switches': inline_serializer('AIOpsKillSwitch', {
        'id': s.UUIDField(), 'scope': s.CharField(), 'market_id': s.CharField(allow_null=True),
        'organization_id': s.UUIDField(allow_null=True), 'organization_name': s.CharField(allow_null=True),
        'reason': s.CharField(), 'created_at': s.DateTimeField(),
    }, many=True),
})

_PROMPT = {'name': s.CharField(), 'version': s.IntegerField(), 'digest': s.CharField(),
           'description': s.CharField(), 'variables': s.ListField(child=s.CharField())}
prompts = inline_serializer('AIOpsPromptList', {**_PERIOD, 'results': inline_serializer('AIOpsPrompt', {
    **_PROMPT, 'calls': s.IntegerField(), 'last_used': s.DateTimeField(allow_null=True)}, many=True)})
prompt = inline_serializer('AIOpsPromptDetail', {
    **_PROMPT, 'template': s.CharField(),
    'versions_in_use': inline_serializer('AIOpsPromptVersion', {
        'version': s.IntegerField(allow_null=True), 'digest': s.CharField(), 'current': s.BooleanField(),
        'calls': s.IntegerField(), 'first_used': s.DateTimeField(), 'last_used': s.DateTimeField()}, many=True)})

models = inline_serializer('AIOpsModelList', {**_PERIOD, 'results': inline_serializer('AIOpsModel', {
    'provider': s.CharField(), 'order': s.IntegerField(), 'configured': s.BooleanField(),
    'breaker_open': s.BooleanField(), 'model': s.CharField(),
    'price': inline_serializer('AIOpsModelPrice', {**PRICE}, allow_null=True),
    'usage': inline_serializer('AIOpsModelUsage', {k: s.IntegerField() for k in
                                                  ('turns', 'tokens_in', 'tokens_out', 'errors')}),
}, many=True)})

_PRICE_ROW = {'id': s.IntegerField(), 'model': s.CharField(), **PRICE}
prices = inline_serializer('AIOpsPriceList', {'results': inline_serializer('AIOpsPrice', {**_PRICE_ROW}, many=True)})
price_added = inline_serializer('AIOpsPriceAdded', {**_PRICE_ROW})

tools = inline_serializer('AIOpsToolList', {**_PERIOD, 'results': inline_serializer('AIOpsTool', {
    'name': s.CharField(), 'side_effect': s.CharField(), 'requires_confirmation': s.BooleanField(),
    'flag': s.CharField(allow_null=True), 'enabled': s.BooleanField(), 'markets': s.ListField(child=s.CharField()),
    'timeout_ms': s.IntegerField(), 'parameters': s.ListField(child=s.CharField()),
    'calls': s.DictField(child=s.IntegerField(), help_text='Outcome → calls in the period'),
}, many=True)})

_EVAL = {'id': s.UUIDField(), 'kind': s.CharField(), 'passed': s.BooleanField(), 'total': s.IntegerField(),
         'failed': s.IntegerField(), 'app_version': s.CharField(), 'duration_ms': s.IntegerField(),
         'created_at': s.DateTimeField(), 'started_by': s.CharField(allow_null=True)}
eval_runs = inline_serializer('AIOpsEvalRunList', {                                 # FBG-128: known suites
    'count': s.IntegerField(),
    'available_suites': s.ListField(child=s.CharField(), help_text='Suite names a run can ask for'),
    'results': inline_serializer(
    'AIOpsEvalRun', {**_EVAL, 'suites': inline_serializer('AIOpsEvalSuite', {
        'suite': s.CharField(), 'total': s.IntegerField(), 'passed': s.IntegerField()}, many=True)}, many=True)})
eval_run = inline_serializer('AIOpsEvalRunDetail', {**_EVAL, 'suites': inline_serializer(  # FBG-128: typed
    'AIOpsEvalSuiteDetail', {
        'suite': s.CharField(), 'total': s.IntegerField(), 'passed': s.IntegerField(),
        'by_language': s.DictField(child=inline_serializer('AIOpsEvalLanguage', {
            'passed': s.IntegerField(), 'total': s.IntegerField()}), help_text='Language code → counts'),
        'failures': inline_serializer('AIOpsEvalFailure', {
            'id': s.CharField(), 'lang': s.CharField(allow_null=True),
            'expected': s.JSONField(), 'got': s.JSONField()}, many=True, help_text='At most 20'),
    }, many=True)})
eval_run_request = inline_serializer('AIOpsEvalRunStart', {
    'suites': s.ListField(child=s.CharField(), required=False,
                          help_text='Suite names (see `available_suites`); absent: every suite'),
    'live': s.BooleanField(required=False, help_text='Refused: live runs use `run_ai_evals --live`')})

class AIOpsTraceSerializer(s.Serializer):
    """One turn (``ops.trace``): no person, no message text."""
    id = s.UUIDField()
    created_at = s.DateTimeField()
    organization_id = s.UUIDField(allow_null=True)
    organization_name = s.CharField(allow_null=True)
    conversation_ref = s.CharField()
    interactive = s.BooleanField()
    route = s.CharField()
    intent = s.CharField()
    prompt_name = s.CharField()
    prompt_version = s.IntegerField(allow_null=True)
    prompt_digest = s.CharField()
    provider = s.CharField()
    model = s.CharField()
    llm_calls = s.IntegerField()
    tokens_in = s.IntegerField()
    tokens_out = s.IntegerField()
    cached_tokens = s.IntegerField()
    pricing = s.CharField()
    cost = s.FloatField(allow_null=True)
    currency = s.CharField()
    latency_ms = s.IntegerField()
    tool_calls = s.ListField(child=s.DictField())
    guard_results = s.ListField(child=s.JSONField())
    grounding_result = s.CharField()
    grounding_codes = s.ListField(child=s.CharField())
    citations = s.ListField(child=s.JSONField())
    fallback_used = s.BooleanField()
    error = s.CharField()


trace = AIOpsTraceSerializer
traces = inline_serializer('AIOpsTraceList', {**_PERIOD, 'count': s.IntegerField(),
                                              'results': AIOpsTraceSerializer(many=True)})

organization_lookup = inline_serializer('AIOpsOrganization', {'id': s.UUIDField(), 'name': s.CharField()}, many=True)
