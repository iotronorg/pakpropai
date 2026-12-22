"""
Which payment route an organization's plan uses, and plans paid by invoice (T-5107; owner 2026-11-30).

* Organizations in ``STRIPE_MARKETS`` (AE, GB, US, CA) pay by Stripe Checkout, with the price for
  their market's currency (``stripe_price_<plan>_<cur>``; USD may use the base ``stripe_price_<plan>``).
* Everyone else (PK) pays by invoice: staff record the payment as a ``ManualInvoice``, which
  activates the plan until the paid period ends. ``billing_gateway`` = safepay / bsecure still
  routes non-Stripe markets to those providers when an admin turns them on.
* A plan paid by invoice falls back to trial ``MANUAL_PLAN_GRACE_DAYS`` after its period ends.
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)
PLANS = ('basic', 'professional', 'enterprise')


def market_of(org) -> str:
    return (getattr(org, 'market_id', None) or getattr(org, 'country', '') or '').upper()


def gateway_for(org, configured: str) -> str:
    """'stripe' in the Stripe markets; elsewhere the configured PK provider, else 'manual' (invoice)."""
    if market_of(org) in {m.upper() for m in settings.STRIPE_MARKETS}:
        return 'stripe'
    return configured if configured in ('safepay', 'bsecure') else 'manual'


def currency_of(org) -> str:
    from apps.markets.registry import get_market_config
    from apps.markets.services import default_country
    return get_market_config(market_of(org) or default_country()).currency


def price_key(org, plan: str) -> list[str]:
    """SystemConfig keys to try, most specific first."""
    cur = currency_of(org).lower()
    keys = [f'stripe_price_{plan}_{cur}']
    if cur == 'usd':
        keys.append(f'stripe_price_{plan}')
    return keys


def catalogue_amount(plan: str, currency: str):
    """The plan's announced price in ``currency`` (``PLAN_PRICES``), or ``None`` while it is to be announced.
    UX-J11: the invoice answer quotes what the catalogue shows, never a placeholder (FBG-010)."""
    return ((getattr(settings, 'PLAN_PRICES', {}) or {}).get(plan) or {}).get(currency)


def invoice_terms(org, plan: str, request=None) -> dict:
    """What the checkout answers when the organization pays by invoice."""
    cur = currency_of(org)
    out = {'checkout_url': None, 'manual': True, 'plan': plan, 'amount': catalogue_amount(plan, cur),
           'currency': cur,
           'instructions': 'We will send an invoice. Your plan starts when the payment is recorded.'}
    if request is not None:
        out['request'] = request_payload(request)
    return out


def request_payload(req) -> dict | None:
    if req is None:
        return None
    return {'id': str(req.pk), 'plan': req.plan, 'status': req.status, 'requested_at': req.requested_at,
            'requested_by_name': getattr(req.requested_by, 'name', None) or None}


def open_request(org):
    from .models import InvoiceRequest
    return (InvoiceRequest.objects.select_related('requested_by')
            .filter(organization=org, status=InvoiceRequest.Status.OPEN).first())


def request_invoice(org, plan: str, *, by=None):
    """
    UX-J11 (owner 2026-12-17): record that ``org`` asked to pay ``plan`` by invoice and tell the platform's
    billing admins (in-app; they record the payment in the admin Billing console). One open request per
    organization: asking again for another plan replaces it; the same plan again changes nothing and
    notifies no one twice. Returns the open request.
    """
    from apps.core.models import AuditLog

    from .models import InvoiceRequest
    if plan not in PLANS:
        raise InvoiceError(f'Unknown plan {plan!r}.')
    with transaction.atomic():
        # QA-BE-046: the first request has no row to lock; without this a double click met the unique constraint (500).
        type(org).objects.select_for_update(no_key=True).get(pk=org.pk)
        req = (InvoiceRequest.objects.select_for_update()
               .filter(organization=org, status=InvoiceRequest.Status.OPEN).first())
        if req is not None and req.plan == plan:
            return req
        if req is None:
            req = InvoiceRequest.objects.create(organization=org, plan=plan, requested_by=by)
        else:
            req.plan, req.requested_by, req.requested_at = plan, by, timezone.now()
            req.save(update_fields=['plan', 'requested_by', 'requested_at'])
    AuditLog.objects.create(actor=by, action=AuditLog.Action.CREATE, target_model='InvoiceRequest',
                            target_id=str(req.pk), detail=f'invoice requested: {plan}')
    transaction.on_commit(lambda: _notify_billing_admins(org, req))
    logger.info('billing.invoice_requested org=%s plan=%s', org.pk, plan)
    return req


def _notify_billing_admins(org, req) -> None:
    from apps.notifications.services import notify_user
    from apps.users.models import User
    admins = User.objects.filter(role=User.Role.ADMIN, is_active=True,
                                 platform_role__in=('super_admin', 'billing_admin'))
    for admin in admins:
        notify_user(admin, title='Invoice requested',
                    message=f'{org.name} asked to pay the {req.plan.title()} plan by invoice. '
                            f'Send the invoice, then record the payment in Billing.',
                    send_whatsapp=False, path='/admin/billing',
                    event='billing.invoice_requested', entity=('organization', str(org.pk)))


def withdraw_request(org, *, by=None) -> bool:
    """The organization no longer wants the plan it asked for. False when nothing was open."""
    from apps.core.models import AuditLog

    from .models import InvoiceRequest
    n = (InvoiceRequest.objects.filter(organization=org, status=InvoiceRequest.Status.OPEN)
         .update(status=InvoiceRequest.Status.WITHDRAWN, closed_at=timezone.now()))
    if n:
        AuditLog.objects.create(actor=by, action=AuditLog.Action.UPDATE, target_model='InvoiceRequest',
                                target_id=str(org.pk), detail='invoice request withdrawn')
    return bool(n)


class InvoiceError(ValueError):
    pass


def record_invoice(org, *, plan: str, amount, currency: str, reference: str, months: int = 1, by=None,
                   note: str = '', paid_at=None):
    """Record a paid invoice and activate the plan. The period continues an unexpired one."""
    from apps.organizations.models import Organization

    from .models import ManualInvoice, OrgSubscription
    if plan not in PLANS:
        raise InvoiceError(f'Unknown plan {plan!r}.')
    if not 1 <= months <= 24:
        raise InvoiceError('An invoice covers 1 to 24 months.')
    if gateway_for(org, '') == 'stripe':
        raise InvoiceError('This organization pays by Stripe.')
    with transaction.atomic():
        org = Organization.objects.select_for_update().get(pk=org.pk)
        sub, _ = OrgSubscription.objects.select_for_update().get_or_create(organization=org)
        today = timezone.localdate()
        start = today
        if (sub.status == OrgSubscription.Status.ACTIVE and sub.current_period_end
                and not sub.stripe_subscription_id and sub.current_period_end.date() > today):
            start = sub.current_period_end.date()
        end = _add_months(start, months)
        inv = ManualInvoice(organization=org, plan=plan, amount=amount, currency=(currency or '').upper(),
                            reference=reference.strip(), period_start=start, period_end=end, recorded_by=by,
                            note=note, paid_at=paid_at or timezone.now())
        inv.full_clean()
        inv.save()
        sub.plan, sub.status = plan, OrgSubscription.Status.ACTIVE
        sub.current_period_end = timezone.make_aware(datetime.combine(end, time.min))
        sub.cancel_at_period_end = False
        sub.save()
        org.plan = plan
        org.save(update_fields=['plan', 'updated_at'])
        from .models import InvoiceRequest                   # UX-J11: the payment answers the request
        InvoiceRequest.objects.filter(organization=org, status=InvoiceRequest.Status.OPEN).update(
            status=InvoiceRequest.Status.FULFILLED, closed_at=timezone.now())
    from apps.core.models import AuditLog
    AuditLog.objects.create(actor=by, action=AuditLog.Action.UPDATE, target_model='ManualInvoice',
                            target_id=str(inv.pk), detail=f'{plan} until {end} ({inv.reference})')
    logger.info('billing.manual_invoice org=%s plan=%s until=%s', org.pk, plan, end)
    return inv


def expire_manual_plans(now=None) -> int:
    """Invoice-paid plans whose period ended more than the grace days ago go back to trial."""
    from apps.organizations.models import Organization

    from .models import OrgSubscription
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.MANUAL_PLAN_GRACE_DAYS)
    n = 0
    for sub in OrgSubscription.objects.filter(status=OrgSubscription.Status.ACTIVE, stripe_subscription_id='',
                                              current_period_end__lt=cutoff).exclude(plan='trial'):
        with transaction.atomic():
            OrgSubscription.objects.filter(pk=sub.pk).update(plan='trial', status=OrgSubscription.Status.CANCELLED)
            Organization.objects.filter(pk=sub.organization_id).update(plan='trial', updated_at=now)
        n += 1
        logger.info('billing.manual_plan_expired org=%s', sub.organization_id)
    return n


def _add_months(d, months: int):
    import calendar
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))
