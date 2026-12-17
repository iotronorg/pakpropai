import io
import logging
import os
from datetime import datetime, time, timedelta

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


def _esc(value) -> str:
    """QA-BE-034: text for a reportlab Paragraph, which parses markup (<a href>, <img src>, <font>)."""
    from xml.sax.saxutils import escape
    return escape(str(value))


def _local_date_str(org) -> str:
    from apps.markets.services import format_local
    return format_local(timezone.now(), org, '%d %B %Y')


def _subject_org(user):
    from apps.core.permissions import primary_org
    try:
        return primary_org(user)
    except Exception:
        return None


def _last_complete_month(local_now):
    """(first day, last day, first day of next month) of the last fully elapsed local month."""
    first_of_this_month = local_now.date().replace(day=1)
    last_month_end      = first_of_this_month - timedelta(days=1)
    return last_month_end.replace(day=1), last_month_end, first_of_this_month


@shared_task
def generate_monthly_reports(now=None):
    """
    Generate a branded PDF report per active organization for its last complete
    calendar month **in the organization's market time zone** (T-1050c).

    Scheduled hourly on UTC day 1, so each market gets its report shortly after
    its own month ends. Idempotent per (org, month): reruns and catch-up are safe.
    """
    from apps.markets.services import market_timezone, org_timezone
    from apps.organizations.models import Organization
    from .models import MonthlyReport
    from .generator import generate_monthly_report_content

    now = now or timezone.now()
    # Summary label: the default market's month (orgs in other zones may differ).
    month_label = _last_complete_month(now.astimezone(market_timezone(None)))[0].strftime('%B %Y')

    orgs      = Organization.objects.filter(is_active=True)
    succeeded = 0
    failed    = 0

    for org in orgs:
        tz = org_timezone(org)
        last_month_start, last_month_end, first_of_this_month = _last_complete_month(now.astimezone(tz))
        start_dt  = datetime.combine(last_month_start, time.min, tzinfo=tz)
        end_dt    = datetime.combine(first_of_this_month, time.min, tzinfo=tz)
        org_label = last_month_start.strftime('%B %Y')
        if MonthlyReport.objects.filter(organization=org, period_start=last_month_start).exists():
            logger.info(f"generate_monthly_reports: skipping {org} — report already exists for {org_label}")
            continue

        report = MonthlyReport.objects.create(
            organization=org,
            period_start=last_month_start,
            period_end=last_month_end,
            status=MonthlyReport.Status.GENERATING,
        )
        try:
            content   = generate_monthly_report_content(org, start_dt, end_dt)
            pdf_bytes = _build_monthly_pdf(org, content, org_label)
            pdf_url   = _upload_monthly_pdf(report, pdf_bytes)

            report.content    = content
            report.pdf_url    = pdf_url
            report.status     = MonthlyReport.Status.READY
            report.ready_at   = timezone.now()
            report.save(update_fields=['content', 'pdf_url', 'status', 'ready_at'])
            succeeded += 1
            logger.info(f"generate_monthly_reports: {org} — {org_label} ready")
        except Exception as exc:
            logger.warning(f"generate_monthly_reports: {org} — {org_label} failed: {exc}")
            report.status = MonthlyReport.Status.FAILED
            report.save(update_fields=['status'])
            failed += 1

    logger.info(
        f"generate_monthly_reports: {month_label} complete — "
        f"succeeded={succeeded}, failed={failed}"
    )
    return {'month': month_label, 'succeeded': succeeded, 'failed': failed}


def _build_monthly_pdf(org, content: dict, month_label: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    )

    BRAND_BLUE = HexColor('#1B4F72')
    GREY       = HexColor('#F2F3F4')

    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(buf, pagesize=A4,
                               leftMargin=inch, rightMargin=inch,
                               topMargin=inch, bottomMargin=inch)
    styles = getSampleStyleSheet()
    H1     = ParagraphStyle('H1', parent=styles['Heading1'],
                            textColor=BRAND_BLUE, fontSize=18, spaceAfter=6)
    H2     = ParagraphStyle('H2', parent=styles['Heading2'],
                            textColor=BRAND_BLUE, fontSize=13, spaceAfter=4)
    BODY   = styles['BodyText']
    SMALL  = ParagraphStyle('Small', parent=BODY, fontSize=8,
                            textColor=HexColor('#666666'))

    story = [
        Paragraph('RealTron AI', ParagraphStyle('Brand', parent=H1, fontSize=22)),
        Paragraph(f'Monthly Report — {month_label}', H1),
        HRFlowable(width='100%', color=BRAND_BLUE, thickness=1.5),
        Spacer(1, 0.15 * inch),
        Paragraph(f'Organization: {_esc(org.name)}', BODY),     # QA-BE-034: stored text is not markup
        Paragraph(f'Period: {month_label}', BODY),
        Spacer(1, 0.25 * inch),
    ]

    # Leads
    leads = content.get('leads', {})
    story += [
        Paragraph('Leads', H2),
        _monthly_kv_table([
            ('Total New Leads',  leads.get('total', 0)),
            ('Qualified',        leads.get('qualified', 0)),
            ('Conversion Rate',  f"{leads.get('conversion_rate', 0)}%"),
            ('Avg Score',        leads.get('avg_score', 0)),
        ]),
        Spacer(1, 0.2 * inch),
    ]

    # Top Agents
    top_agents = content.get('top_agents', [])
    if top_agents:
        story.append(Paragraph('Top Agents', H2))
        rows = [['Agent', 'Closed Deals', 'Rating']]
        rows += [[a['name'], a['closed_deals'], a['rating']] for a in top_agents]
        t = Table(rows, colWidths=['50%', '25%', '25%'])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), BRAND_BLUE),
            ('TEXTCOLOR',  (0, 0), (-1, 0), HexColor('#FFFFFF')),
            ('FONTNAME',   (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE',   (0, 0), (-1, -1), 9),
            ('GRID',       (0, 0), (-1, -1), 0.5, HexColor('#BDC3C7')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [None, GREY]),
            ('TOPPADDING',    (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        story += [t, Spacer(1, 0.2 * inch)]

    # Deals
    deals = content.get('deals', {})
    story += [
        Paragraph('Deal Locks', H2),
        _monthly_kv_table([
            ('Total',     deals.get('total', 0)),
            ('Completed', deals.get('completed', 0)),
            ('Expired',   deals.get('expired', 0)),
            ('Disputed',  deals.get('disputed', 0)),
        ]),
        Spacer(1, 0.2 * inch),
    ]

    # Properties
    props = content.get('properties', {})
    story += [
        Paragraph('Property Listings', H2),
        _monthly_kv_table([
            ('New Listings', props.get('new_listings', 0)),
            ('Avg AI Score', props.get('avg_ai_score', 0)),
        ]),
        Spacer(1, 0.3 * inch),
    ]

    story += [
        HRFlowable(width='100%', color=HexColor('#BDC3C7'), thickness=0.5),
        Paragraph(
            'This report is generated by RealTron AI for informational purposes only.',
            SMALL,
        ),
    ]

    doc.build(story)
    return buf.getvalue()


def _monthly_kv_table(rows: list):
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import Table, TableStyle
    GREY = HexColor('#F2F3F4')
    data = [[k, str(v)] for k, v in rows]
    t = Table(data, colWidths=['45%', '55%'])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), GREY),
        ('FONTNAME',   (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTSIZE',   (0, 0), (-1, -1), 9),
        ('GRID',       (0, 0), (-1, -1), 0.5, HexColor('#BDC3C7')),
        ('ROWBACKGROUNDS', (0, 0), (-1, -1), [None, GREY]),
        ('TOPPADDING',    (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    return t


def _upload_monthly_pdf(report, pdf_bytes: bytes) -> str:
    """QA-BE-017: the URL must not be guessable (the file used to be public at it). It was
    ``monthly_reports/{org}/{month}``: anyone who knew the organization id (every member, past or present)
    could read any month's figures and top agents. Now with a random part, like ``audits/{org}/{uuid}/``.
    Private since 2026-12-15 (owner): read through short-lived signed links (``apps.core.private_files``)."""
    import uuid
    from apps.core.private_files import upload_pdf
    return upload_pdf(pdf_bytes,
                      public_id=f'monthly_reports/{report.organization_id}/{uuid.uuid4().hex}/{report.period_start}')


@shared_task
def generate_report_task(report_id: str):
    """
    Async Celery task: generates report content + PDF, saves to media/reports/,
    sets report.status=READY and report.file_url on success.
    """
    from .models import Report

    try:
        report = Report.objects.select_related('user', 'property').get(id=report_id)
    except Report.DoesNotExist:
        logger.error(f"generate_report_task: report {report_id} not found")
        return

    # QA-BE-043: claim PENDING -> GENERATING in one conditional write. A re-driven copy of this task
    # (redrive_stalled_reports) or a duplicate delivery finds the report taken and does nothing, so the
    # person is never notified twice.
    if not Report.objects.filter(pk=report.pk, status=Report.Status.PENDING).update(
            status=Report.Status.GENERATING):
        logger.info("generate_report_task: report %s is %s, not pending — skipped", report_id, report.status)
        return
    report.status = Report.Status.GENERATING

    try:
        content = _build_content(report)
        pdf_bytes = _build_pdf(report, content)
        file_url = _save_pdf(report, pdf_bytes)

        report.content  = content
        report.file_url = file_url
        report.status   = Report.Status.READY
        report.ready_at = timezone.now()
        report.save(update_fields=['content', 'file_url', 'status', 'ready_at'])

        _notify_user(report)
        logger.info(f"Report {report_id} ({report.report_type}) ready.")

    except Exception as exc:
        logger.exception(f"generate_report_task failed for {report_id}: {exc}")
        report.status = Report.Status.FAILED
        report.save(update_fields=['status'])
        _notify_user(report, failed=True)                       # FBG-142: say it, don't leave it pending


# QA-BE-043: an on-demand report is queued with a direct .delay(), outside the outbox. A message lost on the
# way (broker restart, a worker killed mid-task) left the report "pending" / "generating" for ever: the
# Reports page spun and the hourly quota stayed used. This sweep re-queues it and, past the give-up age,
# fails it so the person is told to try again.
REPORT_REDRIVE_AFTER = timedelta(minutes=10)    # still pending: queue it again (the claim makes it once-only)
REPORT_GIVE_UP_AFTER = timedelta(hours=1)       # still pending or generating: fail it and say so


@shared_task(ignore_result=True)
def redrive_stalled_reports(now=None):
    from .models import Report

    now = now or timezone.now()
    give_up = now - REPORT_GIVE_UP_AFTER
    failed = 0
    stalled = Report.objects.filter(status__in=(Report.Status.PENDING, Report.Status.GENERATING),
                                    created_at__lt=give_up).select_related('user', 'organization')
    for report in stalled:
        if Report.objects.filter(pk=report.pk, status=report.status).update(status=Report.Status.FAILED):
            report.status = Report.Status.FAILED
            _notify_user(report, failed=True)
            failed += 1

    pending = list(Report.objects.filter(status=Report.Status.PENDING, created_at__lt=now - REPORT_REDRIVE_AFTER,
                                         created_at__gte=give_up).values_list('pk', flat=True))
    for pk in pending:
        generate_report_task.delay(str(pk))
    if failed or pending:
        logger.warning("redrive_stalled_reports: %d re-queued, %d failed after %s", len(pending), failed,
                       REPORT_GIVE_UP_AFTER)
    return {'requeued': len(pending), 'failed': failed}


# ─── Content builders ─────────────────────────────────────────────────────────

def _build_content(report) -> dict:
    t = report.report_type
    if t == 'property_analysis':
        return _content_property_analysis(report)
    if t == 'tax_advisory':
        return _content_tax_advisory(report)
    if t == 'loan_eligibility':
        return _content_loan_eligibility(report)
    if t == 'fraud_check':
        return _content_fraud_check(report)
    raise ValueError(f"Unknown report type: {t}")


def _content_property_analysis(report) -> dict:
    """KI-151: the property audit (``AuditEngine``) of the listing. The owner's name is left out: the report
    may be about a public listing of somebody else."""
    from apps.audit.services import AuditEngine
    prop = report.property
    if not prop:
        return {'error': 'No property linked to this report.'}
    if prop.purpose != prop.Purpose.SALE:              # the audit reads the price as the property's value
        return {'error': 'The property analysis covers listings for sale.'}
    return AuditEngine.run(
        city=prop.city or '', location=prop.location or '', property_type=prop.property_type,
        estimated_value=int(prop.price or 0), value_currency=prop.currency,
        area_sqm=float(prop.size_m2) if prop.size_m2 else None,
        description=prop.description or '', country=prop.country or '',
    )


def _audit_pdf(report, content: dict) -> bytes:
    """The property audit's own PDF (its disclaimer and sources included), under the organization's name."""
    from apps.audit.pdf import OrgBrandContext, generate_audit_pdf_bytes
    from apps.audit.tasks import _read_logo
    org = report.organization
    brand = OrgBrandContext(org_name=org.name, brand_color=org.brand_color or '#1B4F72',
                            logo_bytes=_read_logo(org), measurement_system=org.measurement_system) if org else None
    return generate_audit_pdf_bytes(content, brand_context=brand)


def _resolve_org_country(report) -> str:
    """Return the ISO 3166-1 alpha-2 country for this report, or '' if unknown."""
    try:
        if report.property and report.property.organization:
            return report.property.organization.country or ''
    except Exception:
        pass
    try:
        from apps.core.permissions import primary_org
        org = primary_org(report.user)
        return (org.country or '') if org else ''
    except Exception:
        return ''


def _content_tax_advisory(report) -> dict:
    country = _resolve_org_country(report)
    if country != 'PK':
        return {
            'supported': False,
            'country':   country or 'unknown',
            'message': (
                'Detailed tax advisory is currently available for Pakistan (PK) only. '
                'Support for additional markets is on the roadmap. '
                'Please consult a local tax professional for your jurisdiction.'
            ),
        }

    prop  = report.property
    meta  = report.content.get('input', {})  # caller may pre-populate input params

    property_value = meta.get('property_value') or (prop.price if prop else 0) or 0
    ownership_type = meta.get('ownership_type', 'filer')
    holding_years  = meta.get('holding_years', 1)

    # Finance Act 2026 (tax year 2027), reviewed 2026-12-01: 7E withdrawn; advance tax 236K (buyer) / 236C (seller);
    # CGT on the GAIN (needs the purchase price), not on the price.
    from apps.markets.pk.tax import PakistanFBRCalculator
    from apps.markets.calculators.pk import PakistanCalculator
    fbr = PakistanFBRCalculator()
    status = 'filer' if ownership_type == 'filer' else 'non_filer'
    buyer = fbr.calculate_withholding_tax(property_value, status, side='buyer')
    seller = fbr.calculate_withholding_tax(property_value, status, side='seller')
    stamp = int(property_value * PakistanCalculator.STAMP_DUTY)
    purchase_price = meta.get('purchase_price')
    if purchase_price:
        cgt = fbr.calculate_capital_gains_tax(int(purchase_price), int(property_value), int(holding_years), status)
        cgt_rate, cgt_amount = cgt.effective_rate, cgt.cgt_amount
        cgt_note = cgt.breakdown.get('note', '')
    else:
        cgt_rate = fbr.calculate_capital_gains_tax(0, 1, int(holding_years), status).effective_rate
        cgt_amount = None
        cgt_note = 'Rate only: give the purchase price to estimate the tax on the gain.'

    return {
        'supported':       True,
        'country':         'PK',
        'rules_as_of':     fbr.RULES_AS_OF,
        'property_value':  property_value,
        'ownership_type':  ownership_type,
        'holding_years':   holding_years,
        'section_7e': {
            'taxable_value': 0,
            'rate_pct':      0.0,
            'annual_tax':    0,
            'note':          'Section 7E was withdrawn by the Finance Act 2026 (from tax year 2027).',
        },
        'capital_gains_tax': {
            'rate_pct': round(cgt_rate * 100, 2),
            'amount':   cgt_amount,
            'note':     cgt_note,
        },
        'withholding_tax': {
            'rate_pct': round(buyer.effective_rate * 100, 2),
            'amount':   buyer.wht_amount,
            'note':     'Advance tax paid by the buyer at registration (section 236K); adjustable in the return.',
        },
        'seller_withholding_tax': {
            'rate_pct': round(seller.effective_rate * 100, 2),
            'amount':   seller.wht_amount,
            'note':     'Advance tax paid by the seller (section 236C).',
        },
        'stamp_duty': {
            'rate_pct': PakistanCalculator.STAMP_DUTY * 100,
            'amount':   stamp,
            'note':     'Punjab rate; other provinces differ.',
        },
        'total_estimated_liability': buyer.wht_amount + stamp,
    }


def _content_loan_eligibility(report) -> dict:
    meta           = report.content.get('input', {})
    monthly_income = meta.get('monthly_income', 0)
    property_value = meta.get('property_value') or (report.property.price if report.property else 0) or 0
    existing_emis  = meta.get('existing_emis', 0)

    # Apna Ghar / standard bank rules
    max_emi_ratio  = 0.40  # 40% of net income
    max_monthly_emi = max(0, monthly_income * max_emi_ratio - existing_emis)
    # 20-year term @ 18% pa = factor
    rate_monthly = 0.18 / 12
    n = 240  # months
    factor = rate_monthly * (1 + rate_monthly) ** n / ((1 + rate_monthly) ** n - 1) if rate_monthly else 1/n
    max_loan_amount = int(max_monthly_emi / factor) if factor > 0 else 0
    min_down_payment = int(property_value * 0.20)
    loan_needed = max(0, property_value - min_down_payment)
    eligible = max_loan_amount >= loan_needed

    return {
        'monthly_income':    monthly_income,
        'existing_emis':     existing_emis,
        'property_value':    property_value,
        'max_monthly_emi':   int(max_monthly_emi),
        'max_loan_amount':   max_loan_amount,
        'min_down_payment':  min_down_payment,
        'loan_needed':       loan_needed,
        'eligible':          eligible,
        'note': (
            'Eligible for bank financing.'
            if eligible
            else 'Monthly income may be insufficient for this property value at current rates.'
        ),
        'apna_ghar': {
            'subsidy_rate': '5% for first-time buyers under PKR 5M',
            'max_loan':     5_000_000,
            'term_years':   20,
        },
    }


def _content_fraud_check(report) -> dict:
    prop = report.property
    if not prop:
        return {'error': 'No property linked for fraud check.'}

    from apps.verification.models import Verification
    from apps.verification.services import FraudCheckService

    verifications = Verification.objects.filter(property=prop).order_by('-created_at')[:1]
    latest_v = verifications.first()

    # Blacklist check on owner phone
    owner_phone = prop.owner.phone if prop.owner else ''
    blacklisted = FraudCheckService.is_blacklisted(owner_phone) if owner_phone else False
    # KI-101 (owner decision 2026-11-30): only staff and the listing's own organization learn that the
    # owner is blacklisted; anyone else is told a risk needs review and to contact support.
    detail = _sees_owner_flags(report.user if report.user_id else None, prop)

    owner = {'owner_blacklisted': blacklisted} if detail else {'support_review': blacklisted}
    return {
        'property_id':     str(prop.id),
        'property_title':  prop.title,
        'legal_status':    prop.legal_status,
        'risk_level':      prop.risk_level,
        'ai_score':        prop.ai_score,
        **owner,
        'latest_verification': {
            'status':       latest_v.status if latest_v else None,
            'signal_score': latest_v.signal_score if latest_v else None,
            'fraud_flags':  latest_v.fraud_flags if latest_v else [],
        } if latest_v else None,
        'risk_summary': _fraud_risk_summary(prop, latest_v, blacklisted, detail),
    }


def _sees_owner_flags(user, prop) -> bool:
    """Platform staff, or an active member of the listing's own organization."""
    from apps.properties.lifecycle import is_staff
    if is_staff(user):
        return True
    if user is None or not prop.organization_id:
        return False
    from apps.organizations.models import OrganizationMembership
    return OrganizationMembership.objects.filter(user=user, organization_id=prop.organization_id,
                                                 is_active=True).exists()


def _fraud_risk_summary(prop, verification, blacklisted: bool, detail: bool = True) -> str:
    issues = []
    if blacklisted:
        issues.append('Owner phone is blacklisted' if detail
                      else 'A risk indicator needs review: contact support before you pay anything')
    if prop.legal_status in ('disputed', 'unverified'):
        issues.append(f'Legal status is {prop.legal_status}')
    if prop.risk_level == 'high':
        issues.append('AI risk level is HIGH')
    if verification and verification.fraud_flags:
        issues.append(f"{len(verification.fraud_flags)} fraud flag(s) on verification")
    if not issues:
        return 'No significant fraud risk indicators detected.'
    return 'Risk indicators found: ' + '; '.join(issues) + '.'


# ─── PDF builder ──────────────────────────────────────────────────────────────

def _build_pdf(report, content: dict) -> bytes:
    """Build a simple but professional PDF for any report type."""
    if report.report_type == 'property_analysis' and 'error' not in content:
        return _audit_pdf(report, content)
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    )

    BRAND_BLUE = HexColor('#1B4F72')
    GREEN      = HexColor('#27AE60')
    GREY       = HexColor('#F2F3F4')

    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(buf, pagesize=A4,
                               leftMargin=inch, rightMargin=inch,
                               topMargin=inch, bottomMargin=inch)
    styles = getSampleStyleSheet()
    H1     = ParagraphStyle('H1', parent=styles['Heading1'],
                            textColor=BRAND_BLUE, fontSize=18, spaceAfter=6)
    H2     = ParagraphStyle('H2', parent=styles['Heading2'],
                            textColor=BRAND_BLUE, fontSize=13, spaceAfter=4)
    BODY   = styles['BodyText']
    SMALL  = ParagraphStyle('Small', parent=BODY, fontSize=8, textColor=HexColor('#666666'))

    title_map = {
        'property_analysis': 'Property Analysis Report',
        'tax_advisory':      'Tax Advisory Report',
        'loan_eligibility':  'Loan Eligibility Report',
        'fraud_check':       'Fraud Check Report',
    }

    story = [
        Paragraph('RealTron AI', ParagraphStyle('Brand', parent=H1, fontSize=22)),
        Paragraph(title_map.get(report.report_type, 'Report'), H1),
        HRFlowable(width='100%', color=BRAND_BLUE, thickness=1.5),
        Spacer(1, 0.15 * inch),
        Paragraph(f"Prepared for: {_esc(report.user.phone)}", BODY),
        Paragraph(f"Date: {_local_date_str(_subject_org(report.user))}", BODY),
        Spacer(1, 0.25 * inch),
    ]

    if report.property:
        story += [
            Paragraph('Property', H2),
            _kv_table([
                ('Title',    report.property.title),
                ('City',     report.property.city),
                ('Location', report.property.location),
                ('Type',     report.property.property_type),
                ('Price',    f"{report.property.currency} {report.property.price:,}" if report.property.price else '—'),
            ]),
            Spacer(1, 0.2 * inch),
        ]

    # Flatten content dict into readable sections
    story += _content_to_story(content, H2, BODY)

    story += [
        Spacer(1, 0.3 * inch),
        HRFlowable(width='100%', color=HexColor('#BDC3C7'), thickness=0.5),
        Paragraph(
            'This report is generated by RealTron AI for informational purposes only. '
            'It does not constitute legal or financial advice.',
            SMALL,
        ),
    ]

    doc.build(story)
    return buf.getvalue()


def _kv_table(rows: list):
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import Table, TableStyle
    GREY = HexColor('#F2F3F4')
    data = [[k, str(v)] for k, v in rows]
    t = Table(data, colWidths=['35%', '65%'])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), GREY),
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('GRID', (0, 0), (-1, -1), 0.5, HexColor('#BDC3C7')),
        ('ROWBACKGROUNDS', (0, 0), (-1, -1), [None, GREY]),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    return t


def _content_to_story(content: dict, H2, BODY) -> list:
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.units import inch
    from reportlab.lib.colors import HexColor

    story = []
    for key, val in content.items():
        if key in ('error',):
            story.append(Paragraph(f"⚠ {_esc(val)}", BODY))
            continue
        if isinstance(val, dict):
            story.append(Paragraph(_esc(key.replace('_', ' ').title()), H2))
            rows = [(k.replace('_', ' ').title(), str(v)) for k, v in val.items()]
            story.append(_kv_table(rows))
            story.append(Spacer(1, 0.15 * inch))
        elif isinstance(val, list):
            story.append(Paragraph(_esc(key.replace('_', ' ').title()), H2))
            for item in val:
                story.append(Paragraph(f"• {_esc(item)}", BODY))
            story.append(Spacer(1, 0.1 * inch))
        else:
            label = key.replace('_', ' ').title()
            story.append(Paragraph(f"<b>{_esc(label)}:</b> {_esc(val)}", BODY))
    return story


# ─── File storage ─────────────────────────────────────────────────────────────

def _save_pdf(report, pdf_bytes: bytes) -> str:
    """Upload the PDF privately (owner 2026-12-15); the API hands out short-lived signed links."""
    from apps.core.private_files import upload_pdf
    return upload_pdf(pdf_bytes, public_id=f'reports/{report.id}')


# ─── Notification ─────────────────────────────────────────────────────────────

def _notify_user(report, failed: bool = False):
    """``report_ready`` / ``report_failed`` to the person who asked; FBG-142: opens the Reports page of
    the report's organization (``/w/{org}/reports``)."""
    try:
        title_map = {
            'property_analysis': 'Property Analysis',
            'tax_advisory':      'Tax Advisory',
            'loan_eligibility':  'Loan Eligibility',
            'fraud_check':       'Fraud Check',
        }
        label = title_map.get(report.report_type, 'Report')
        from apps.notifications.services import notify_user
        org_id = report.organization_id
        common = {'event': 'report.failed' if failed else 'report.ready',
                  'path': f'/w/{org_id}/reports' if org_id else '',
                  'entity': ('report', report.pk), 'organization': report.organization}
        if failed:
            notify_user(report.user, title=f"{label} Report Failed",
                        message=f"Your {label} report could not be made. Please try again.",
                        event_type='report_ready', send_whatsapp=False, **common)
            return
        notify_user(
            report.user,
            title=f"{label} Report Ready",
            # Owner 2026-12-15: no file link in messages (they stay on phones); the notification opens Reports.
            message=(
                f"✅ *Your {label} Report is Ready*\n\n"
                f"Open Reports in RealTron AI to download it."
            ),
            event_type='report_ready',
            **common,
        )
    except Exception as exc:
        logger.warning(f"Failed to notify user {report.user_id} for report {report.id}: {exc}")