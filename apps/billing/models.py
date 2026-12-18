import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone


class OrgSubscription(models.Model):

    class Status(models.TextChoices):
        ACTIVE    = 'active',    'Active'
        PAST_DUE  = 'past_due',  'Past Due'
        CANCELLED = 'cancelled', 'Cancelled'
        TRIALING  = 'trialing',  'Trialing'
        INCOMPLETE = 'incomplete', 'Incomplete'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField(
        'organizations.Organization',
        on_delete=models.CASCADE,
        related_name='subscription',
    )
    stripe_customer_id    = models.CharField(max_length=200, blank=True, db_index=True)
    stripe_subscription_id = models.CharField(max_length=200, blank=True, db_index=True)
    plan                  = models.CharField(max_length=30, default='trial')
    status                = models.CharField(
        max_length=20, choices=Status.choices, default=Status.TRIALING
    )
    current_period_end    = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end  = models.BooleanField(default=False)
    created_at            = models.DateTimeField(auto_now_add=True)
    updated_at            = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_subscriptions'

    def __str__(self):
        return f"{self.organization.name} — {self.plan} ({self.status})"


class WebhookEvent(models.Model):
    """
    Idempotency guard for inbound webhooks from payment gateways.
    Each (gateway, event_id) pair is processed at most once.
    """
    gateway      = models.CharField(max_length=30)
    event_id     = models.CharField(max_length=500)
    processed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table         = 'billing_webhook_events'
        unique_together  = [('gateway', 'event_id')]
        indexes          = [models.Index(fields=['gateway', 'event_id'])]

    def __str__(self):
        return f"{self.gateway}:{self.event_id}"


class ManualInvoice(models.Model):
    """A plan payment received outside Stripe, recorded by staff (T-5107; owner: PK by invoice).

    Saving a paid invoice activates the plan until ``period_end`` (see billing.manual).
    """
    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('organizations.Organization', on_delete=models.PROTECT,
                                     related_name='manual_invoices')
    plan         = models.CharField(max_length=30)
    amount       = models.DecimalField(max_digits=14, decimal_places=2)
    currency     = models.CharField(max_length=3)
    reference    = models.CharField(max_length=100, help_text='Bank transfer / receipt reference')
    period_start = models.DateField()
    period_end   = models.DateField()
    paid_at      = models.DateTimeField(default=timezone.now)
    recorded_by  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    note         = models.CharField(max_length=500, blank=True, default='')
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_manual_invoices'
        ordering = ['-paid_at']
        constraints = [
            models.UniqueConstraint(fields=['reference'], name='manual_invoice_reference_once'),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='manual_invoice_positive'),
            models.CheckConstraint(condition=models.Q(period_end__gt=models.F('period_start')),
                                   name='manual_invoice_period'),
        ]

    def __str__(self):
        return f'{self.reference} {self.plan} {self.amount} {self.currency}'



class InvoiceRequest(models.Model):
    """UX-J11 (owner 2026-12-17): an organization that pays by invoice asked for a plan. Billing admins are
    told; it stays open on both sides until staff record the payment (fulfilled) or the organization
    withdraws it. At most one open request per organization (a new choice replaces the plan)."""

    class Status(models.TextChoices):
        OPEN      = 'open',      'Open'
        FULFILLED = 'fulfilled', 'Fulfilled'
        WITHDRAWN = 'withdrawn', 'Withdrawn'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE,
                                     related_name='invoice_requests')
    plan         = models.CharField(max_length=30)
    status       = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    requested_at = models.DateTimeField(default=timezone.now)
    closed_at    = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'billing_invoice_requests'
        ordering = ['requested_at']
        constraints = [
            models.UniqueConstraint(fields=['organization'], condition=models.Q(status='open'),
                                    name='invoice_request_one_open'),
        ]

    def __str__(self):
        return f'{self.organization_id} {self.plan} {self.status}'
