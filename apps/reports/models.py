
import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone


class Report(models.Model):

    class ReportType(models.TextChoices):
        PROPERTY_ANALYSIS = 'property_analysis', 'Property Analysis'
        TAX_ADVISORY      = 'tax_advisory',      'Tax Advisory'
        LOAN_ELIGIBILITY  = 'loan_eligibility',  'Loan Eligibility'
        FRAUD_CHECK       = 'fraud_check',       'Fraud Check'
        LEADS_CSV         = 'leads_csv',         'Leads export (CSV)'        # FBG-023
        LISTINGS_CSV      = 'listings_csv',      'Listings export (CSV)'     # FBG-023

    class Status(models.TextChoices):
        PENDING    = 'pending',    'Pending'
        GENERATING = 'generating', 'Generating'
        READY      = 'ready',      'Ready'
        FAILED     = 'failed',     'Failed'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user        = models.ForeignKey(
                      settings.AUTH_USER_MODEL,
                      on_delete=models.CASCADE,
                      related_name='reports'
                  )
    property    = models.ForeignKey(
                      'properties.Property',
                      on_delete=models.SET_NULL,
                      null=True, blank=True,
                      related_name='reports'
                  )
    # FBG-142: the organization the report was made in (the caller's active one); null = none.
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, null=True,
                                     blank=True, related_name='reports')
    report_type = models.CharField(max_length=30, choices=ReportType.choices)
    status      = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    content     = models.JSONField(default=dict, blank=True)   # AI-generated content
    file_url    = models.URLField(blank=True)                  # R2 PDF URL
    created_at  = models.DateTimeField(auto_now_add=True)
    ready_at    = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'reports'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.report_type} — {self.user.phone} ({self.status})"


class MonthlyReport(models.Model):

    class Status(models.TextChoices):
        PENDING    = 'pending',    'Pending'
        GENERATING = 'generating', 'Generating'
        READY      = 'ready',      'Ready'
        FAILED     = 'failed',     'Failed'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
                       'organizations.Organization',
                       on_delete=models.CASCADE,
                       related_name='monthly_reports',
                   )
    period_start = models.DateField()
    period_end   = models.DateField()
    status       = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    pdf_url      = models.URLField(blank=True)
    content      = models.JSONField(default=dict, blank=True)
    created_at   = models.DateTimeField(auto_now_add=True)
    ready_at     = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table        = 'monthly_reports'
        ordering        = ['-period_start']
        unique_together = ('organization', 'period_start')

    def __str__(self):
        return f"MonthlyReport {self.period_start:%Y-%m} — {self.organization} ({self.status})"