import uuid
from django.db import models
from django.conf import settings

from apps.ai.vector import VectorField
from apps.core.crypto import EncryptedTextField


class TokenUsageRecord(models.Model):
    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org        = models.ForeignKey(
                     'organizations.Organization',
                     on_delete=models.CASCADE,
                     related_name='token_usage_records',
                 )
    tokens_in  = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    model      = models.CharField(max_length=80, default='gemini-1.5-flash')
    intent     = models.CharField(max_length=60, blank=True, null=True)
    cache_hit  = models.BooleanField(default=False)
    timestamp  = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'ai_token_usage_records'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['org', 'timestamp']),
        ]

    def __str__(self):
        return f"{self.org_id} — {self.model} in={self.tokens_in} out={self.tokens_out} cache={self.cache_hit}"


class AIInteraction(models.Model):
    """
    Logs every Gemini call — for cost tracking, debugging, and cache analysis.
    """
    class InteractionType(models.TextChoices):
        INTENT_CLASSIFY = 'intent_classify', 'Intent Classification'
        PROPERTY_SCORE  = 'property_score',  'Property Scoring'
        OCR             = 'ocr',             'Document OCR'
        TAX_ADVISORY    = 'tax_advisory',     'Tax Advisory'
        LOAN_CHECK      = 'loan_check',       'Loan Check'
        FRAUD_CHECK     = 'fraud_check',      'Fraud Check'
        VOICE_TRANSCRIBE = 'voice_transcribe', 'Voice Transcription'
        REPORT_GEN      = 'report_gen',       'Report Generation'
        CHAT            = 'chat',             'Conversation turn'
        LEAD_SUMMARY    = 'lead_summary',     'Lead summary'
        REPLY_SUGGEST   = 'reply_suggest',    'Reply suggestions'
        RE_ENGAGEMENT   = 're_engagement',    'Re-engagement message'
        LISTING_ASSIST  = 'listing_assist',   'Listing assistant'
        INVESTMENT_COMMENTARY = 'investment_commentary', 'Investment commentary'   # T-4010
        IMAGE_REVIEW    = 'image_review',     'Listing photo check'   # KI-086
        COMPARISON_NARRATIVE = 'comparison_narrative', 'Comparison narrative'      # T-4030

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user             = models.ForeignKey(
                           settings.AUTH_USER_MODEL,
                           on_delete=models.SET_NULL,
                           null=True, blank=True,
                           related_name='ai_interactions'
                       )
    # ADR-115: whose call it was; null = the platform's (and every row before 2026-12-19)
    organization     = models.ForeignKey('organizations.Organization', on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='ai_interactions')
    # True: the organization's own provider answered, False: the platform's
    own_provider     = models.BooleanField(default=False, db_default=False)
    interaction_type = models.CharField(max_length=30, choices=InteractionType.choices)
    prompt_tokens    = models.PositiveIntegerField(default=0)
    response_tokens  = models.PositiveIntegerField(default=0)
    model_used       = models.CharField(max_length=50, default='gemini-1.5-flash')
    # T-1120: which provider answered and which registered prompt produced the input.
    provider         = models.CharField(max_length=20, blank=True, default='', db_default='')
    prompt_name      = models.CharField(max_length=80, blank=True, default='', db_default='')
    prompt_version   = models.PositiveSmallIntegerField(null=True, blank=True)
    prompt_digest    = models.CharField(max_length=12, blank=True, default='', db_default='')
    was_cached       = models.BooleanField(default=False)
    response_ms      = models.PositiveIntegerField(default=0)   # latency
    input_data       = models.JSONField(default=dict, blank=True)
    output_data      = models.JSONField(default=dict, blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ai_interactions'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['organization', 'created_at'], name='ai_inter_org_created')]

    def __str__(self):
        return f"{self.interaction_type} — {self.model_used} ({self.prompt_tokens}+{self.response_tokens} tokens)"

class PendingAction(models.Model):
    """
    A side-effect tool call waiting for (or resolved by) the user's explicit
    confirmation (T-2012, ADR-030, MVP acceptance 8).

    Written by ``apps.ai.confirmation`` only. The stored arguments are what
    runs: the model cannot change them after the user has seen ``prompt``.
    """
    class Status(models.TextChoices):
        PENDING    = 'pending',    'Pending'
        EXECUTING  = 'executing',  'Executing'
        EXECUTED   = 'executed',   'Executed'
        FAILED     = 'failed',     'Failed'
        DECLINED   = 'declined',   'Declined'
        SUPERSEDED = 'superseded', 'Superseded'
        EXPIRED    = 'expired',    'Expired'

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # "<org id or 'global'>:<phone>", the same scope as the conversation history.
    conversation     = models.ForeignKey('conversations.Conversation', on_delete=models.CASCADE,
                                         null=True, blank=True, related_name='pending_actions')
    conversation_key = models.CharField(max_length=80, db_index=True)
    organization     = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE,
                                         null=True, blank=True, related_name='ai_pending_actions')
    user             = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                         null=True, blank=True, related_name='ai_pending_actions')
    turn_id          = models.CharField(max_length=32, blank=True, default='')
    tool             = models.CharField(max_length=60)
    side_effect      = models.CharField(max_length=20)
    args             = EncryptedTextField()             # JSON
    args_hash        = models.CharField(max_length=64)
    prompt           = EncryptedTextField()             # exactly what the user was shown
    status           = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    # True only until the next message: a later bare "yes" answers something else.
    awaiting_reply   = models.BooleanField(default=True)
    confirmed_via    = models.CharField(max_length=10, blank=True, default='')   # message | api
    result           = models.JSONField(default=dict, blank=True)                # non-personal outcome only
    created_at       = models.DateTimeField(auto_now_add=True)
    expires_at       = models.DateTimeField()
    confirmed_at     = models.DateTimeField(null=True, blank=True)
    resolved_at      = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ai_pending_actions'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['user', 'status'], name='ai_pending_user_status'),
                   models.Index(fields=['created_at'], name='ai_pending_created')]
        constraints = [models.UniqueConstraint(fields=['conversation_key'],
                                               condition=models.Q(status='pending'),
                                               name='ai_pending_one_per_conversation')]

    def __str__(self):
        return f'{self.tool} [{self.status}]'

    @property
    def phone(self) -> str:
        contact = self.conversation_key.split(':', 1)[1]
        if contact.startswith('web-'):           # web chats have no phone in the key
            return (self.user.phone or '').lstrip('+') if self.user else ''
        return contact


class ModelPrice(models.Model):
    """
    What a provider charges for a model (T-2011), entered by operators from the
    provider's price list. Nothing is seeded: an unpriced call has no cost
    rather than a guessed one. A price change is a new row.
    """
    model           = models.CharField(max_length=80)
    effective_from  = models.DateField()
    currency        = models.CharField(max_length=3, default='USD')
    input_per_mtok  = models.DecimalField(max_digits=12, decimal_places=6)
    cached_per_mtok = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True,
                                          help_text='Cached input; empty = same as input')
    output_per_mtok = models.DecimalField(max_digits=12, decimal_places=6)

    class Meta:
        db_table = 'ai_model_prices'
        ordering = ['model', '-effective_from']
        constraints = [
            models.UniqueConstraint(fields=['model', 'effective_from'], name='ai_model_price_unique'),
            models.CheckConstraint(condition=models.Q(input_per_mtok__gte=0, output_per_mtok__gte=0)
                                   & (models.Q(cached_per_mtok__isnull=True) | models.Q(cached_per_mtok__gte=0)),
                                   name='ai_model_price_non_negative'),
        ]

    def __str__(self):
        return f'{self.model} from {self.effective_from}'


class AITrace(models.Model):
    """One assistant turn: route, prompt, usage, cost, checks (AI spec §10). No message text."""
    class Route(models.TextChoices):
        LLM           = 'llm',           'Model'
        DIRECT        = 'direct',        'Deterministic'
        CONFIRMATION  = 'confirmation',  'Confirmation reply'
        CACHE         = 'cache',         'Semantic cache'
        GUARD_BLOCKED = 'guard_blocked', 'Blocked input'
        THROTTLED     = 'throttled',     'Budget throttle'
        STOPPED       = 'stopped',       'Kill switch'

    class Pricing(models.TextChoices):
        NO_CALLS = 'no_calls', 'No model calls'
        PRICED   = 'priced',   'Priced'
        UNPRICED = 'unpriced', 'Price or usage missing'

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization     = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE,
                                         null=True, blank=True, related_name='ai_traces')
    user             = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                         null=True, blank=True, related_name='ai_traces')
    conversation_ref = models.CharField(max_length=64, blank=True, default='')   # keyed hash, not the phone
    interactive      = models.BooleanField(default=True)
    route            = models.CharField(max_length=15, choices=Route.choices, default=Route.LLM)
    intent           = models.CharField(max_length=60, blank=True, default='')
    prompt_name      = models.CharField(max_length=80, blank=True, default='')
    prompt_version   = models.PositiveSmallIntegerField(null=True, blank=True)
    prompt_digest    = models.CharField(max_length=12, blank=True, default='')
    provider         = models.CharField(max_length=20, blank=True, default='')
    model            = models.CharField(max_length=80, blank=True, default='')
    llm_calls        = models.PositiveSmallIntegerField(default=0)
    tokens_in        = models.PositiveIntegerField(default=0)
    tokens_out       = models.PositiveIntegerField(default=0)
    cached_tokens    = models.PositiveIntegerField(default=0)
    pricing          = models.CharField(max_length=10, choices=Pricing.choices, default=Pricing.NO_CALLS)
    cost             = models.DecimalField(max_digits=14, decimal_places=8, null=True, blank=True)
    currency         = models.CharField(max_length=3, blank=True, default='')
    latency_ms       = models.PositiveIntegerField(default=0)
    tool_calls       = models.JSONField(default=list, blank=True)     # name/status/ms only, no arguments
    guard_results    = models.JSONField(default=list, blank=True)
    # passed | corrected | fallback | error (runtime, T-2013); skipped (proposal); blocked (legacy check)
    grounding_result = models.CharField(max_length=10, blank=True, default='')
    grounding_codes  = models.JSONField(default=list, blank=True)     # violation codes of the first draft
    citations        = models.JSONField(default=list, blank=True)     # listing ids the reply used (FR-AI-007)
    fallback_used    = models.BooleanField(default=False)
    error            = models.CharField(max_length=80, blank=True, default='')
    created_at       = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ai_traces'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['organization', 'created_at'], name='ai_trace_org_created'),
                   models.Index(fields=['created_at'], name='ai_trace_created')]

    def __str__(self):
        return f'{self.route} {self.model} {self.created_at:%Y-%m-%d %H:%M}'


class AIKillSwitch(models.Model):
    """
    One stop of the assistant (T-2070, ADR-043): the platform, a market or an
    organization. In force while ``released_at`` is null; rows are kept as history.
    Written through ``apps.ai.kill_switch`` only.
    """
    class Scope(models.TextChoices):
        PLATFORM     = 'platform',     'Platform'
        MARKET       = 'market',       'Market'
        ORGANIZATION = 'organization', 'Organization'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scope        = models.CharField(max_length=12, choices=Scope.choices)
    market       = models.ForeignKey('markets.Market', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='ai_kill_switches')
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='ai_kill_switches')
    reason       = models.CharField(max_length=300)
    created_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    created_at   = models.DateTimeField(auto_now_add=True)
    released_by  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    released_at  = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ai_kill_switches'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(name='ai_kill_switch_target', condition=(
                models.Q(scope='platform', market__isnull=True, organization__isnull=True)
                | models.Q(scope='market', market__isnull=False, organization__isnull=True)
                | models.Q(scope='organization', market__isnull=True, organization__isnull=False))),
            # At most one stop in force per target.
            models.UniqueConstraint(fields=['scope'], name='ai_kill_switch_one_platform',
                                    condition=models.Q(scope='platform', released_at__isnull=True)),
            models.UniqueConstraint(fields=['market'], name='ai_kill_switch_one_market',
                                    condition=models.Q(scope='market', released_at__isnull=True)),
            models.UniqueConstraint(fields=['organization'], name='ai_kill_switch_one_org',
                                    condition=models.Q(scope='organization', released_at__isnull=True)),
        ]

    def __str__(self):
        return f'{self.scope} {self.market_id or self.organization_id or ""}'.strip()


class AIEvalRun(models.Model):
    """
    One run of the deterministic eval suites from the AI ops console (T-3090, ADR-061).
    CI runs the same suites as its gate; this keeps a history operators can compare.
    Live (paid) runs stay on the command line (``run_ai_evals --live``).
    """
    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind        = models.CharField(max_length=10, default='offline')
    passed      = models.BooleanField()
    total       = models.PositiveIntegerField(default=0)
    failed      = models.PositiveIntegerField(default=0)
    suites      = models.JSONField(default=list)          # [{suite, total, passed, by_language, failures[:20]}]
    started_by  = models.CharField(max_length=64, blank=True, default='')     # user id; not a FK, history stays
    app_version = models.CharField(max_length=64, blank=True, default='')
    duration_ms = models.PositiveIntegerField(default=0)
    created_at  = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'ai_eval_runs'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.kind} {"passed" if self.passed else "failed"} {self.created_at:%Y-%m-%d %H:%M}'


class KnowledgeChunk(models.Model):
    """
    One retrievable passage of market or organization knowledge (T-4040c, AI spec §7, ADR-080).

    ``organization`` NULL = the market's own knowledge, shown to every conversation in that market.
    Lives on the primary database only (apps.infra.db_router.PRIMARY_ONLY). Never holds listings:
    listing facts come from search_listings / get_listing.
    """
    market = models.CharField(max_length=2, db_index=True)
    organization = models.ForeignKey('organizations.Organization', null=True, blank=True,
                                     on_delete=models.CASCADE, related_name='knowledge_chunks')
    language = models.CharField(max_length=8, default='en')
    source = models.CharField(max_length=200, help_text='Stable source key, e.g. market.PK.knowledge or a file name')
    title = models.CharField(max_length=200, help_text='Shown in citations')
    section = models.CharField(max_length=200, blank=True)
    position = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    effective_date = models.DateField(null=True, blank=True)
    review_by = models.DateField(null=True, blank=True, help_text='After this date answers say it may be outdated')
    content = models.TextField()
    content_sha256 = models.CharField(max_length=64)
    embedding = VectorField(dimensions=768, null=True, blank=True)
    embedding_model = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ai_knowledge_chunks'
        ordering = ('source', 'position')
        constraints = [models.UniqueConstraint(fields=('market', 'organization', 'source', 'position'),
                                               name='knowledge_chunk_position_uniq',
                                               nulls_distinct=False)]

    def __str__(self):
        return f'{self.market} {self.title} #{self.position}'


class AIProviderConfig(models.Model):
    """
    One AI provider an organization set up (ADR-115). At most one is in use (``is_active``); without one the
    organization uses the platform's AI. Written through ``apps.ai.providers`` only; the key is encrypted at
    rest and never leaves the server.
    """
    class Provider(models.TextChoices):
        LOCAL    = 'local',    'Local'
        GEMINI   = 'gemini',   'Google Gemini'
        CLAUDE   = 'claude',   'Anthropic Claude'
        OPENAI   = 'openai',   'OpenAI'
        DEEPSEEK = 'deepseek', 'DeepSeek'

    class Status(models.TextChoices):
        UNTESTED  = 'untested',  'Not tested'
        CONNECTED = 'connected', 'Connected'
        FAILED    = 'failed',    'Connection failed'

    id              = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization    = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE,
                                        related_name='ai_provider_configs')
    provider        = models.CharField(max_length=20, choices=Provider.choices)
    api_key         = EncryptedTextField(blank=True, default='')
    key_hint        = models.CharField(max_length=4, blank=True, default='')      # last four characters
    model           = models.CharField(max_length=120, blank=True, default='')
    base_url        = models.CharField(max_length=300, blank=True, default='')
    options         = models.JSONField(default=dict, blank=True)      # provider-specific, see providers.CATALOGUE
    # Owner decision 2026-12-19: voice notes and knowledge search may use the platform's AI only if allowed here.
    platform_for_missing = models.BooleanField(default=False)
    is_active       = models.BooleanField(default=False)
    status          = models.CharField(max_length=10, choices=Status.choices, default=Status.UNTESTED)
    last_error_code = models.CharField(max_length=40, blank=True, default='')
    last_tested_at  = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    activated_at    = models.DateTimeField(null=True, blank=True)
    updated_by      = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='+')
    created_at      = models.DateTimeField(auto_now_add=True)
    updated_at      = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ai_provider_configs'
        ordering = ['organization', 'provider']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'provider'], name='ai_provider_one_per_org'),
            models.UniqueConstraint(fields=['organization'], condition=models.Q(is_active=True),
                                    name='ai_provider_one_active'),
        ]

    def __str__(self):
        return f'{self.organization_id} {self.provider}{" (active)" if self.is_active else ""}'
