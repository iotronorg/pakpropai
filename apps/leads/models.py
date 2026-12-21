import builtins
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from apps.markets.services import default_currency  # ADR-019
from apps.organizations.sandbox import SandboxFollowsOrg
from django.conf import settings


class Lead(SandboxFollowsOrg, models.Model):

    class Source(models.TextChoices):
        WHATSAPP       = 'whatsapp',       'WhatsApp'
        REFERRAL       = 'referral',       'Referral'
        REFERRAL_VIRAL = 'referral_viral', 'Viral Referral'
        WEB            = 'web',            'Web Portal'
        MANUAL         = 'manual',         'Manual Entry'

    class Intent(models.TextChoices):
        BUY    = 'buy',    'Buying'
        SELL   = 'sell',   'Selling'
        RENT   = 'rent',   'Renting'
        INVEST = 'invest', 'Investing'
        LOAN   = 'loan',   'Loan Inquiry'
        TAX    = 'tax',    'Tax Advisory'

    class Status(models.TextChoices):
        NEW               = 'new',               'New'
        WARM              = 'warm',              'Warm'
        QUALIFIED         = 'qualified',         'Qualified'
        COLD              = 'cold',              'Cold'
        BLOCKED_MALICIOUS = 'blocked_malicious', 'Blocked — Malicious'

    class RoutingState(models.TextChoices):
        AI_QUEUE       = 'ai_queue',       'AI Routing Queue (unscoped)'
        ORG_QUEUE      = 'org_queue',      'Organization Queue (org-scoped, unassigned)'
        AGENT_ASSIGNED = 'agent_assigned', 'Agent Assigned'
        CLOSED         = 'closed',         'Closed / Converted'

    id             = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user           = models.ForeignKey(
                         settings.AUTH_USER_MODEL,
                         on_delete=models.CASCADE,
                         related_name='leads'
                     )
    organization   = models.ForeignKey(
                         'organizations.Organization',
                         on_delete=models.SET_NULL,
                         null=True, blank=True,
                         related_name='leads',
                         help_text='Organization this lead is scoped to (null = platform-wide / AI queue)',
                     )
    assigned_agent = models.ForeignKey(
                         'agents.Agent',
                         on_delete=models.SET_NULL,
                         null=True, blank=True,
                         related_name='assigned_leads',
                         help_text='Agent responsible for following up this lead',
                     )

    # ── AI routing state machine ────────────────────────────────────────────────
    routing_state  = models.CharField(
                         max_length=20,
                         choices=RoutingState.choices,
                         default=RoutingState.AI_QUEUE,
                         db_index=True,
                         help_text=(
                             'AI_QUEUE → unscoped; ORG_QUEUE → org-scoped but no agent yet; '
                             'AGENT_ASSIGNED → assigned; CLOSED → converted/disqualified'
                         ),
                     )
    priority       = models.SmallIntegerField(
                         default=0,
                         help_text='Higher = more urgent. AI sets this; agents/admins can override.',
                     )

    intent         = models.CharField(max_length=20, choices=Intent.choices, null=True, blank=True)
    score          = models.SmallIntegerField(default=0)
    intent_signals = models.JSONField(default=dict, blank=True)
    score_factors  = models.JSONField(default=dict, blank=True)
    city_interest  = models.CharField(max_length=100, blank=True)
    last_known_lat = models.DecimalField(
                         max_digits=9, decimal_places=6,
                         null=True, blank=True,
                         help_text='WGS-84 latitude from last dropped location pin',
                     )
    last_known_lon = models.DecimalField(
                         max_digits=9, decimal_places=6,
                         null=True, blank=True,
                         help_text='WGS-84 longitude from last dropped location pin',
                     )

    # ── Budget — stored with ISO 4217 currency code ─────────────────────────────
    budget_min      = models.BigIntegerField(null=True, blank=True)
    budget_max      = models.BigIntegerField(null=True, blank=True)
    budget_currency = models.CharField(
                          max_length=3, default=default_currency,
                          help_text='ISO 4217 currency code for budget_min/max, e.g. PKR, AED, USD',
                      )

    source              = models.CharField(max_length=20, choices=Source.choices, default=Source.WHATSAPP)
    referral_code       = models.CharField(max_length=40, blank=True, default='',
                              help_text='Viral referral link code that originated this lead')
    status              = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    # T-3030 (ADR-062): where the organization's team has the lead. ``status`` stays the
    # AI's qualification; null = the organization's first stage (leads from before stages).
    stage               = models.ForeignKey('PipelineStage', on_delete=models.PROTECT, null=True, blank=True,
                                            related_name='leads')
    stage_changed_at    = models.DateTimeField(null=True, blank=True)
    notes               = models.TextField(blank=True)
    last_contacted_at   = models.DateTimeField(null=True, blank=True)
    follow_up_sent_at   = models.DateTimeField(null=True, blank=True)
    last_scored_at      = models.DateTimeField(auto_now=True)
    created_at          = models.DateTimeField(auto_now_add=True)
    is_sandbox          = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'leads'
        ordering = ['-score', '-created_at']
        indexes  = [
            models.Index(fields=['routing_state']),
            models.Index(fields=['organization', 'routing_state']),
            models.Index(fields=['priority']),
            models.Index(fields=['user']),
            models.Index(fields=['user', '-created_at']),
            # FBG-015: the leads table (organization by stage, agent's own list)
            models.Index(fields=['organization', 'stage', '-created_at'], name='lead_org_stage_created_idx'),
            models.Index(fields=['assigned_agent', '-created_at'], name='lead_agent_created_idx'),
        ]

    # ADR-002 / T-1040: ``is_sandbox`` is derived by ``SandboxFollowsOrg.save`` (on
    # insert and when ``organization`` changes); unscoped leads are live.

    def crm_messages(self):
        """Messages the lead's own organization may read: never another lister's thread."""
        return self.messages.filter(models.Q(enquiry__isnull=True) | (
            models.Q(enquiry__organization_id=self.organization_id) if self.organization_id
            else models.Q(enquiry__organization__isnull=True, enquiry__lead_id=self.pk,
                          enquiry__kind__in=('agent', 'platform'))))

    def clean(self):
        if self.budget_min is not None and self.budget_max is not None:
            if self.budget_min > self.budget_max:
                raise ValidationError({'budget_min': 'Minimum budget cannot exceed maximum budget.'})

    def __str__(self):
        return f"Lead: {self.user.phone} — score {self.score}"


class PipelineStage(models.Model):
    """
    One column of an organization's lead pipeline (T-3030, ADR-062). Each
    organization gets the default stages on first use and may rename, add,
    reorder and archive them. ``kind`` says whether a lead there is still open,
    won or lost; won and lost close the lead's routing.
    """
    class Kind(models.TextChoices):
        OPEN = 'open', 'Open'
        WON  = 'won',  'Won'
        LOST = 'lost', 'Lost'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE,
                                     related_name='pipeline_stages')
    key          = models.SlugField(max_length=40)
    name         = models.CharField(max_length=60)
    kind         = models.CharField(max_length=4, choices=Kind.choices, default=Kind.OPEN)
    position     = models.PositiveSmallIntegerField(default=0)
    archived_at  = models.DateTimeField(null=True, blank=True)
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'lead_pipeline_stages'
        ordering = ['organization', 'position']
        constraints = [models.UniqueConstraint(fields=['organization', 'key'], name='pipeline_stage_key_unique')]

    def __str__(self):
        return f'{self.name} ({self.kind})'


class LeadActivity(models.Model):
    """Chronological timeline of all events on a lead."""

    class ActionType(models.TextChoices):
        CREATED    = 'created',    'Lead Created'
        ASSIGNED   = 'assigned',   'Agent Assigned'
        STATUS     = 'status',     'Status Changed'
        NOTE       = 'note',       'Note Added'
        CONTACTED  = 'contacted',  'Client Contacted'
        SCORED     = 'scored',     'Score Updated'
        DEAL_LOCK  = 'deal_lock',  'Deal Lock Initiated'
        HANDOVER   = 'handover',   'Handover'
        STAGE      = 'stage',      'Pipeline Stage Changed'
        OFFER      = 'offer',      'Offer'                       # T-4060

    lead       = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='activities')
    actor      = models.ForeignKey(
                     settings.AUTH_USER_MODEL,
                     on_delete=models.SET_NULL,
                     null=True, blank=True,
                     related_name='lead_activities',
                 )
    action     = models.CharField(max_length=20, choices=ActionType.choices)
    notes      = models.TextField(blank=True)
    meta       = models.JSONField(default=dict, blank=True, help_text='e.g. {"old_status": "new", "new_status": "warm"}')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'lead_activities'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.action} on Lead {self.lead_id}"


class Appointment(models.Model):
    """Property visit or meeting scheduled between a lead and an agent."""

    class Status(models.TextChoices):
        SCHEDULED  = 'scheduled',  'Scheduled'
        CONFIRMED  = 'confirmed',  'Confirmed'
        COMPLETED  = 'completed',  'Completed'
        CANCELLED  = 'cancelled',  'Cancelled'
        NO_SHOW    = 'no_show',    'No Show'
        RESCHEDULED = 'rescheduled', 'Rescheduled'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead         = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='appointments')
    property     = models.ForeignKey(
                       'properties.Property',
                       on_delete=models.SET_NULL,
                       null=True, blank=True,
                       related_name='appointments',
                   )
    agent        = models.ForeignKey(
                       'agents.Agent',
                       on_delete=models.SET_NULL,
                       null=True, blank=True,
                       related_name='appointments',
                   )
    scheduled_at      = models.DateTimeField()
    duration_minutes  = models.PositiveSmallIntegerField(default=60)
    status            = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)
    notes             = models.TextField(blank=True)
    reminder_sent_at  = models.DateTimeField(null=True, blank=True)
    # T-2060 (FR-APT-003…006)
    enquiry           = models.ForeignKey('enquiries.Enquiry', on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='appointments')
    timezone          = models.CharField(max_length=64, blank=True, default='', db_default='', help_text='IANA zone of the property')
    location          = models.CharField(max_length=300, blank=True, default='', db_default='', help_text='Where to meet (shown to the visitor)')
    meeting_url       = models.URLField(blank=True, default='', db_default='', help_text='Virtual viewing link')
    participants      = models.JSONField(default=list, blank=True, db_default=[], help_text='Names of other visitors')
    day_reminder_sent_at  = models.DateTimeField(null=True, blank=True)
    feedback_requested_at = models.DateTimeField(null=True, blank=True)
    created_by        = models.ForeignKey(
                            settings.AUTH_USER_MODEL,
                            on_delete=models.SET_NULL,
                            null=True, blank=True,
                            related_name='created_appointments',
                        )
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'appointments'
        ordering = ['scheduled_at']
        indexes  = [
            models.Index(fields=['scheduled_at']),
            models.Index(fields=['status']),
        ]

    @builtins.property      # `property` is a field of this model
    def ends_at(self):
        from datetime import timedelta
        return self.scheduled_at + timedelta(minutes=self.duration_minutes)

    def __str__(self):
        return f"Appointment [{self.status}] — {self.lead} @ {self.scheduled_at:%Y-%m-%d %H:%M}"


class ConversationMessage(models.Model):
    """
    The message log (T-3100b, ADR-064): CRM notes and sends, enquiry threads and,
    since phase B, every WhatsApp message (``session`` set, written once by
    ``apps.whatsapp.history.record``; ``lead`` is the organization's lead of the
    person, or empty when there is none yet).
    """

    class MsgType(models.TextChoices):
        TEXT     = 'text',     'Text'
        AUDIO    = 'audio',    'Audio'
        IMAGE    = 'image',    'Image'
        DOCUMENT = 'document', 'Document'
        TEMPLATE = 'template', 'Template'
        INTERACTIVE = 'interactive', 'Interactive'           # FBG-012

    class DeliveryStatus(models.TextChoices):                # FBG-018
        QUEUED    = 'queued',    'Queued'
        SENT      = 'sent',      'Sent'
        DELIVERED = 'delivered', 'Delivered'
        READ      = 'read',      'Read'
        FAILED    = 'failed',    'Failed'

    class Direction(models.TextChoices):
        INBOUND  = 'inbound',  'Inbound (from client)'
        OUTBOUND = 'outbound', 'Outbound (to client)'

    class Channel(models.TextChoices):
        WHATSAPP  = 'whatsapp',  'WhatsApp'
        DASHBOARD = 'dashboard', 'Dashboard Note'
        IN_APP    = 'in_app',    'In-app thread'

    id        = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead      = models.ForeignKey(Lead, on_delete=models.CASCADE, null=True, blank=True, related_name='messages')
    session   = models.ForeignKey('whatsapp.WhatsAppSession', on_delete=models.CASCADE, null=True, blank=True,
                                  related_name='log_messages')            # T-3100b: WhatsApp rows
    organization = models.ForeignKey('organizations.Organization', on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name='+')       # the WhatsApp number's organization
    enquiry   = models.ForeignKey('enquiries.Enquiry', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='messages')      # in-app thread (T-2050)
    direction = models.CharField(max_length=10, choices=Direction.choices)
    channel   = models.CharField(max_length=20, choices=Channel.choices,
                                 default=Channel.WHATSAPP)
    body      = models.TextField()
    sender    = models.ForeignKey(
                    settings.AUTH_USER_MODEL,
                    on_delete=models.SET_NULL,
                    null=True, blank=True,
                    related_name='sent_crm_messages',
                    help_text='Set for outbound dashboard messages; null for inbound/AI replies'
                )
    wa_message_id = models.CharField(max_length=200, blank=True, db_index=True)
    msg_type   = models.CharField(max_length=20, choices=MsgType.choices, default=MsgType.TEXT)
    media_id   = models.CharField(max_length=100, blank=True, default='')
    media_url  = models.URLField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    # FBG-018 / FBG-060: outbound delivery (Meta status webhooks) and send idempotency
    delivery_status = models.CharField(max_length=10, choices=DeliveryStatus.choices, blank=True, default='',
                                       db_default='')
    status_at       = models.DateTimeField(null=True, blank=True)
    error_code      = models.CharField(max_length=40, blank=True, default='', db_default='')
    idempotency_key = models.CharField(max_length=100, blank=True, default='', db_default='')

    class Meta:
        db_table = 'conversation_messages'
        ordering = ['created_at']
        constraints = [
            models.UniqueConstraint(fields=['session', 'wa_message_id'], condition=~models.Q(wa_message_id=''),
                                    name='conv_msg_session_wa_id_unique'),
            models.UniqueConstraint(fields=['sender', 'idempotency_key'], condition=~models.Q(idempotency_key=''),
                                    name='conv_msg_sender_idem_unique'),
        ]

    def __str__(self):
        return f"{self.direction} [{self.channel}] — lead {self.lead_id}"


class LeadScoreHistory(models.Model):
    """Immutable log of every intent-score change on a lead."""

    lead       = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='score_history')
    old_score  = models.SmallIntegerField()
    new_score  = models.SmallIntegerField()
    changed_by = models.ForeignKey(
                     settings.AUTH_USER_MODEL,
                     on_delete=models.SET_NULL,
                     null=True, blank=True,
                     related_name='lead_score_changes',
                 )
    reason     = models.CharField(max_length=200, blank=True, help_text='e.g. "AI rescored", "manual override"')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'lead_score_history'
        ordering = ['-created_at']

    def __str__(self):
        return f"Lead {self.lead_id}: {self.old_score} → {self.new_score}"


class CRMContact(models.Model):
    """
    What an organization keeps about one person (T-3100, FR-CRM-001, ADR-064): a name
    of its own and tags. The person is ``user``; their requirements are their leads in
    the organization. Rows without ``user`` are from before (phone only) and linked by
    ``leads 0027`` where the phone is a registered person. New rows store no phone.
    """

    class Source(models.TextChoices):
        WHATSAPP = 'whatsapp', 'WhatsApp'
        MANUAL   = 'manual',   'Manual Entry'
        IMPORT   = 'import',   'Bulk Import'

    organization = models.ForeignKey(
        'organizations.Organization',
        on_delete=models.CASCADE,
        related_name='crm_contacts',
    )
    user       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                                   related_name='crm_contacts')
    phone      = models.CharField(max_length=20, blank=True, default='',
                                  help_text='Deprecated (rows from before T-3100); E.164')
    name       = models.CharField(max_length=100, blank=True)
    source     = models.CharField(max_length=20, choices=Source.choices, default=Source.WHATSAPP)
    tags       = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table        = 'crm_contacts'
        indexes         = [models.Index(fields=['organization', 'phone'])]
        constraints     = [
            models.UniqueConstraint(fields=['organization', 'user'], condition=models.Q(user__isnull=False),
                                    name='crm_contact_org_user_unique'),
            models.UniqueConstraint(fields=['organization', 'phone'], condition=~models.Q(phone=''),
                                    name='crm_contact_org_phone_unique'),
        ]

    def __str__(self):
        return f"{self.name or self.user_id or self.phone} ({self.organization_id})"


class ClientProfile(models.Model):
    """Deprecated (T-3100, ADR-064): nothing writes or reads it; dropped in the contract phase."""
    contact            = models.OneToOneField(CRMContact, on_delete=models.CASCADE,
                             related_name='client_profile')
    wa_phone_number    = models.CharField(max_length=20)
    last_active_at     = models.DateTimeField(null=True, blank=True)
    preferred_lang     = models.CharField(max_length=10, default='en')
    conversation_count = models.IntegerField(default=0)

    class Meta:
        db_table = 'client_profiles'

    def __str__(self):
        return f"ClientProfile({self.wa_phone_number})"

class LeadOffer(models.Model):
    """
    An offer on a lead (T-4060, FR-CRM-009, ADR-068): who offered what, for which listing,
    and what happened to it. A counter-offer is a new row pointing at the one it answers
    (``previous``), which becomes ``countered``; the chain is the negotiation.
    Recording offers moves no money and changes no listing.
    """

    class Status(models.TextChoices):
        OPEN      = 'open',      'Open'
        COUNTERED = 'countered', 'Countered'
        ACCEPTED  = 'accepted',  'Accepted'
        REJECTED  = 'rejected',  'Rejected'
        WITHDRAWN = 'withdrawn', 'Withdrawn'
        EXPIRED   = 'expired',   'Expired'

    class Party(models.TextChoices):
        CLIENT       = 'client',       'Client (the lead)'
        COUNTERPARTY = 'counterparty', 'Owner / landlord side'

    class Basis(models.TextChoices):
        TOTAL     = 'total',     'Total'
        PER_MONTH = 'per_month', 'Per month'
        PER_YEAR  = 'per_year',  'Per year'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead         = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='offers')
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='lead_offers')
    property     = models.ForeignKey('properties.Property', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='lead_offers')
    previous     = models.OneToOneField('self', on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='counter')
    party        = models.CharField(max_length=12, choices=Party.choices, default=Party.CLIENT)
    amount       = models.BigIntegerField()
    currency     = models.CharField(max_length=3)
    basis        = models.CharField(max_length=10, choices=Basis.choices, default=Basis.TOTAL)
    conditions   = models.TextField(blank=True, max_length=1000)
    expires_at   = models.DateTimeField(null=True, blank=True)
    status       = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    decided_at   = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    created_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     related_name='+')
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lead_offers'
        ordering = ['-created_at', 'pk']
        indexes  = [models.Index(fields=['organization', 'status', '-created_at'], name='lead_offer_org_status'),
                    models.Index(fields=['status', 'expires_at'], name='lead_offer_expiry')]
        constraints = [
            models.UniqueConstraint(fields=['lead', 'property'], condition=models.Q(status='accepted'),
                                    name='lead_offer_one_accepted'),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='lead_offer_amount_positive'),
        ]

    def __str__(self):
        return f'{self.currency} {self.amount:,} ({self.status})'


class LeadTask(models.Model):
    """
    A follow-up on a lead with a due time and one reminder (T-3020, FR-CRM-004, ADR-057).
    The organization is the lead's, fixed at creation; the assignee is an agent of it.
    """

    class Status(models.TextChoices):
        OPEN      = 'open',      'Open'
        DONE      = 'done',      'Done'
        CANCELLED = 'cancelled', 'Cancelled'

    class Kind(models.TextChoices):
        CALL      = 'call',      'Call'
        MESSAGE   = 'message',   'Message'
        MEETING   = 'meeting',   'Meeting'
        DOCUMENTS = 'documents', 'Documents'
        OTHER     = 'other',     'Other'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead         = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='tasks')
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='lead_tasks')
    assignee     = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='lead_tasks')
    kind         = models.CharField(max_length=12, choices=Kind.choices, default=Kind.CALL)
    title        = models.CharField(max_length=200)
    notes        = models.TextField(blank=True, max_length=2000)
    due_at       = models.DateTimeField()
    remind_at    = models.DateTimeField()
    reminded_at  = models.DateTimeField(null=True, blank=True)
    status       = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     related_name='+')
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lead_tasks'
        ordering = ['due_at', 'pk']
        indexes  = [
            models.Index(fields=['organization', 'status', 'due_at'], name='lead_task_org_due'),
            models.Index(fields=['assignee', 'status', 'due_at'], name='lead_task_assignee_due'),
            models.Index(fields=['remind_at'], name='lead_task_remind_due',
                         condition=models.Q(status='open', reminded_at__isnull=True)),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(remind_at__lte=models.F('due_at')), name='lead_task_remind_before_due'),
        ]

    def __str__(self):
        return f'{self.title} ({self.status}, due {self.due_at:%Y-%m-%d %H:%M})'


class AssignmentRules(models.Model):
    """
    How an organization's new leads are given to its agents (T-3040, FR-CRM-007,
    ADR-063). No row = the defaults, which are the matching from before rules
    (best match, city required, specialization preferred, no cap).

    Each match is ``off``, ``prefer`` (keep the agents that match; everyone when
    nobody does) or ``require`` (nobody matches → the lead waits in the queue).
    """
    class Strategy(models.TextChoices):
        BEST_MATCH   = 'best_match',   'Best match (rating, verification, city, load)'
        ROUND_ROBIN  = 'round_robin',  'Round robin'
        LEAST_LOADED = 'least_loaded', 'Fewest open leads'

    class Match(models.TextChoices):
        OFF     = 'off',     'Ignore'
        PREFER  = 'prefer',  'Prefer'
        REQUIRE = 'require', 'Require'

    id                   = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization         = models.OneToOneField('organizations.Organization', on_delete=models.CASCADE,
                                                related_name='assignment_rules')
    strategy             = models.CharField(max_length=12, choices=Strategy.choices, default=Strategy.BEST_MATCH)
    match_city           = models.CharField(max_length=7, choices=Match.choices, default=Match.REQUIRE)
    match_area           = models.CharField(max_length=7, choices=Match.choices, default=Match.OFF)
    match_language       = models.CharField(max_length=7, choices=Match.choices, default=Match.OFF)
    match_specialization = models.CharField(max_length=7, choices=Match.choices, default=Match.PREFER)
    only_available       = models.BooleanField(default=False, help_text='Skip agents marked busy or offline')
    max_open_leads       = models.PositiveSmallIntegerField(null=True, blank=True,
                                                            help_text='Open leads per agent; empty = no cap')
    last_agent           = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL, null=True, blank=True,
                                             related_name='+', help_text='Round-robin position')
    updated_by           = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                             blank=True, related_name='+')
    updated_at           = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lead_assignment_rules'

    def __str__(self):
        return f'{self.organization_id}: {self.strategy}'


class AgentRouting(models.Model):
    """One agent's lead routing in one organization (T-3040): paused, or a cap of their own."""
    id             = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization   = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE,
                                       related_name='agent_routing')
    agent          = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, related_name='routing')
    accepts_leads  = models.BooleanField(default=True)
    max_open_leads = models.PositiveSmallIntegerField(null=True, blank=True,
                                                      help_text="Overrides the organization's cap")
    updated_by     = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')
    updated_at     = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lead_agent_routing'
        constraints = [models.UniqueConstraint(fields=['organization', 'agent'], name='agent_routing_unique')]

    def __str__(self):
        return f'{self.agent_id} in {self.organization_id}'


class UnifiedMessage(models.Model):
    """
    One read view over the message log and the old WhatsApp log (T-3100, GAP-016,
    ADR-064): the SQL view ``unified_messages`` (``leads 0028``), not a table. An old
    CRM mirror of a WhatsApp message is left out when the WhatsApp row exists (that
    row, with its session and media, shows instead; this also hides KI-073 mirrors
    filed under another organization); a WhatsApp row copied by the backfill shows once.
    Ids are plain columns, so filter on ``row_id``/``lead_id``/``session_id`` (indexed
    in the base tables). Read through ``apps.leads.contacts``.
    """
    id              = models.CharField(primary_key=True, max_length=50)     # 'crm:<uuid>' or 'wa:<uuid>'
    source          = models.CharField(max_length=10)                       # crm | whatsapp
    row_id          = models.UUIDField()
    lead_id         = models.UUIDField(null=True)
    session         = models.ForeignKey('whatsapp.WhatsAppSession', on_delete=models.DO_NOTHING, null=True,
                                        db_constraint=False, related_name='+')
    enquiry_id      = models.UUIDField(null=True)
    organization_id = models.UUIDField(null=True)
    sender_id       = models.UUIDField(null=True)
    direction       = models.CharField(max_length=10)
    channel         = models.CharField(max_length=20)
    msg_type        = models.CharField(max_length=20)
    body            = models.TextField()
    wa_message_id   = models.CharField(max_length=200)
    has_media       = models.BooleanField()
    media_url       = models.CharField(max_length=200)
    created_at      = models.DateTimeField()
    delivery_status = models.CharField(max_length=10)             # FBG-063 ('' = unknown)
    status_at       = models.DateTimeField(null=True)
    error_code      = models.CharField(max_length=40)

    class Meta:
        managed  = False
        db_table = 'unified_messages'
        ordering = ['created_at']


class LeadListing(models.Model):
    """
    FBG-148: a listing the team kept for a lead ("add to the lead's matches" from Find listings).
    Unlike ``properties/recommended/?lead=`` (computed each time) these are chosen by a person.
    """
    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead       = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='saved_listings')
    property   = models.ForeignKey('properties.Property', on_delete=models.CASCADE, related_name='saved_for_leads')
    added_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    note       = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'lead_saved_listings'
        ordering = ['-created_at', 'pk']
        constraints = [models.UniqueConstraint(fields=['lead', 'property'], name='lead_saved_listing_unique')]

    def __str__(self):
        return f'{self.property_id} kept for lead {self.lead_id}'
