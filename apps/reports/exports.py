"""
Organization data exports (FBG-023): ``POST reports/generate/ {report_type: leads_csv|listings_csv}``.

* Owners and org admins of the active organization (platform admins: their own org, if any).
* The report row records the organization; the CSV is built when downloaded
  (``GET reports/{id}/download/``), streamed to the person who asked, never uploaded or kept
  (personal data), and every download is audited. Leads whose person withheld contact
  details have an empty phone.
* Optional filters (body): leads ``status``, ``created_after``, ``created_before``; listings ``status``.
"""
from __future__ import annotations

import csv
import re
from decimal import Decimal

from django.http import StreamingHttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

LEAD_COLUMNS = ('id', 'name', 'phone', 'intent', 'status', 'score', 'source', 'city_interest', 'budget_min',
                'budget_max', 'budget_currency', 'stage', 'assigned_agent', 'created_at', 'last_contacted_at')
LISTING_COLUMNS = ('id', 'ref_no', 'title', 'status', 'listing_type', 'property_type', 'city', 'location', 'price',
                   'currency', 'listed_by_agent', 'created_at', 'expires_at')
MAX_ROWS = 50_000


def _org(user):
    from apps.core.scope import ADMINS, org_role
    org, role = org_role(user)
    return org if role in ADMINS or (user.role == 'admin' and org is not None) else None


def _export_org(user, report_type):
    """The organization ``user`` may export ``report_type`` from now, or None."""
    from apps.core.scope import LEAD_ADMINS, is_admin_for
    org = _org(user)
    if user.role == 'admin' and report_type == 'leads_csv' and not is_admin_for(user, LEAD_ADMINS):
        org = None                                           # KI-159
    return org


def _may_still_export(user, org, report_type) -> bool:
    """
    QA-BE-015: the rows are read at download, so the right to export is checked again then, for the
    report's own organization (named as if by X-Organization-ID, whatever the request selected). Before,
    an owner or admin who was removed or demoted kept downloading the organization's current leads with
    an old report id: reports do not expire.
    """
    from apps.core.context import _requested_org
    token = _requested_org.set(str(org.pk))
    try:
        now = _export_org(user, report_type)
    finally:
        _requested_org.reset(token)
    return now is not None and now.pk == org.pk


def start_export(request, report_type):
    from .models import Report
    org = _export_org(request.user, report_type)
    if org is None:
        return Response({'detail': "Only the organization's owners and admins export its data.",
                         'error_info': {'code': 'permission_denied'}}, status=status.HTTP_403_FORBIDDEN)
    data = request.data if isinstance(request.data, dict) else {}
    filters = {k: str(data[k])[:40] for k in ('status', 'created_after', 'created_before') if data.get(k)}
    _check_filters(report_type, filters)                     # FBG-143: refused now, not inside the download
    report = Report.objects.create(user=request.user, organization=org, report_type=report_type,
                                   status=Report.Status.READY, ready_at=timezone.now(),
                                   content={'organization_id': str(org.pk), 'filters': filters})
    return Response({'id': str(report.id), 'report_type': report_type, 'status': report.status,
                     'created_at': report.created_at.isoformat(),
                     'download': f'/api/v1/reports/{report.id}/download/'}, status=status.HTTP_202_ACCEPTED)


def _check_filters(report_type, filters):
    """FBG-143: 400 with field errors for a status or day the export could not use."""
    from rest_framework.exceptions import ValidationError
    errors = {}
    if report_type == 'leads_csv':
        from apps.leads.list_filters import _when
        from apps.leads.models import Lead
        if filters.get('status') and filters['status'] not in Lead.Status.values:
            errors['status'] = f"One of: {', '.join(Lead.Status.values)}."
        days = {}
        for name in ('created_after', 'created_before'):
            try:
                days[name] = _when(filters, name)
            except ValidationError as exc:
                errors.update(exc.detail)
        if days.get('created_after') and days.get('created_before') and \
                days['created_after'] >= days['created_before']:
            errors['created_before'] = 'Must be after created_after.'
    else:
        from apps.properties.models import Property
        if filters.get('status') and filters['status'] not in Property.Status.values:
            errors['status'] = f"One of: {', '.join(Property.Status.values)}."
        for name in ('created_after', 'created_before'):
            if filters.get(name):
                errors[name] = 'Listings exports filter by status only.'
    if errors:
        raise ValidationError(errors)


class _Echo:
    def write(self, value):
        return value


def _lead_rows(org, filters):
    from apps.leads.list_filters import _when
    from apps.leads.models import Lead
    from apps.leads.privacy import withheld_q
    from django.db.models import Case, When, Value, BooleanField
    qs = (Lead.objects.filter(organization=org).select_related('user', 'stage', 'assigned_agent')
          .annotate(hidden=Case(When(withheld_q(), then=Value(True)), default=Value(False),
                                output_field=BooleanField())).order_by('-created_at'))
    if filters.get('status'):
        qs = qs.filter(status=filters['status'])
    if (a := _when(filters, 'created_after')) is not None:
        qs = qs.filter(created_at__gte=a)
    if (b := _when(filters, 'created_before')) is not None:
        qs = qs.filter(created_at__lt=b)
    yield LEAD_COLUMNS
    for l in qs[:MAX_ROWS].iterator(chunk_size=1000):
        yield (l.pk, getattr(l.user, 'name', '') or '', '' if l.hidden else getattr(l.user, 'phone', '') or '',
               l.intent, l.status, l.score, l.source, l.city_interest, l.budget_min, l.budget_max,
               l.budget_currency, getattr(l.stage, 'name', '') if l.stage_id else '',
               l.assigned_agent.name if l.assigned_agent_id else '', l.created_at.isoformat(),
               l.last_contacted_at.isoformat() if l.last_contacted_at else '')


def _listing_rows(org, filters):
    from apps.properties.models import Property
    qs = Property.objects.filter(organization=org).select_related('listed_by_agent').order_by('-created_at')
    if filters.get('status'):
        qs = qs.filter(status=filters['status'])
    yield LISTING_COLUMNS
    for p in qs[:MAX_ROWS].iterator(chunk_size=1000):
        yield (p.pk, p.ref_no, p.title, p.status, getattr(p, 'listing_type', ''), getattr(p, 'property_type', ''),
               p.city, p.location, p.price, p.currency, p.listed_by_agent.name if p.listed_by_agent_id else '',
               p.created_at.isoformat(), p.expires_at.isoformat() if getattr(p, 'expires_at', None) else '')


_PHONE = re.compile(r'\+\d{6,15}')


def _safe(value):
    """Neutralise spreadsheet formulas (CSV injection). Numbers and phone numbers (``+`` and digits
    only, which a spreadsheet cannot run) are written as they are (FBG-143)."""
    if value is None:
        return ''
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return str(value)
    text = str(value)
    if _PHONE.fullmatch(text):
        return text
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def stream_export(request, report):
    from apps.organizations.models import Organization
    org = Organization.objects.filter(pk=(report.content or {}).get('organization_id')).first()
    if org is None or report.user_id != request.user.pk:
        return Response({'detail': 'Report not found.'}, status=status.HTTP_404_NOT_FOUND)
    if not _may_still_export(request.user, org, report.report_type):                    # QA-BE-015
        return Response({'detail': "Only the organization's owners and admins export its data.",
                         'error_info': {'code': 'permission_denied'}}, status=status.HTTP_403_FORBIDDEN)
    filters = (report.content or {}).get('filters') or {}
    rows = _lead_rows(org, filters) if report.report_type == 'leads_csv' else _listing_rows(org, filters)
    writer = csv.writer(_Echo())
    from apps.core.audit import safe_record
    safe_record('organization.data_exported', category='privacy', actor=request.user, organization=org,
                target=org, meta={'report_id': str(report.pk), 'type': report.report_type, 'filters': filters})
    resp = StreamingHttpResponse((writer.writerow([_safe(v) for v in row]) for row in rows),
                                 content_type='text/csv; charset=utf-8')
    name = f"{report.report_type.replace('_csv', '')}-{timezone.localdate():%Y%m%d}.csv"
    resp['Content-Disposition'] = f'attachment; filename="{name}"'
    resp['Cache-Control'] = 'private, no-store'
    return resp
