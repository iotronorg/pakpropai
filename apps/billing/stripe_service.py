import logging

import stripe
from django.conf import settings
from django.db import transaction


def _stripe_key() -> str:
    from apps.config.services import stripe_secret_key   # late: avoids an import cycle at startup
    return stripe_secret_key()

logger = logging.getLogger(__name__)


class WebhookNotConfigured(ValueError):
    """No signing secret, so no event can be trusted."""


class BillingUnavailableError(Exception):
    pass

# Plan slug → Stripe Price ID env key
_PLAN_PRICE_KEY = {
    'basic':        'STRIPE_PRICE_BASIC',
    'professional': 'STRIPE_PRICE_PROFESSIONAL',
    'enterprise':   'STRIPE_PRICE_ENTERPRISE',
}


def _api_key() -> str:
    return _stripe_key()


def _price_id(plan: str) -> str:
    env_key = _PLAN_PRICE_KEY.get(plan, '')
    return getattr(settings, env_key, '') if env_key else ''


# QA-BE-010: what a Stripe subscription status means for the plan. Only a paid (or trialling) subscription
# grants it; past_due keeps it while Stripe retries the card; the ending states put the org back on trial.
# Anything else (incomplete: first payment not made yet) is recorded without changing the plan.
GRANTING_STATUSES = frozenset({'active', 'trialing'})
ENDED_STATUSES = frozenset({'canceled', 'unpaid', 'incomplete_expired', 'paused'})
# QA-BE-011: a Checkout session that has been paid for. Bank debits complete the session "unpaid" and pay later
# (checkout.session.async_payment_succeeded).
PAID_SESSION = frozenset({'paid', 'no_payment_required'})


def plan_for_price(price_id: str) -> str | None:
    """QA-BE-013: the plan a Stripe price sells (the price configured for it), or None."""
    if not price_id:
        return None
    for plan in _PLAN_PRICE_KEY:
        if _price_id(plan) == price_id:
            return plan
    return None


def _subscription_plan(subscription: dict) -> str | None:
    """The plan the subscription pays for now: from its price (changes in the Customer Portal), else the
    plan written into its metadata at checkout. None when neither names a known plan."""
    for item in ((subscription.get('items') or {}).get('data') or []):
        if plan := plan_for_price(((item or {}).get('price') or {}).get('id', '')):
            return plan
    plan = (subscription.get('metadata') or {}).get('plan')
    return plan if plan in _PLAN_PRICE_KEY else None


def as_dict(obj) -> dict:
    """A verified Stripe object as plain data (StripeObject is no longer a dict)."""
    return obj.to_dict() if isinstance(obj, stripe.StripeObject) else dict(obj)


class StripeService:

    @classmethod
    def get_or_create_customer(cls, org) -> str:
        """Return existing Stripe customer ID or create a new one."""
        from apps.billing.models import OrgSubscription
        sub, _ = OrgSubscription.objects.get_or_create(organization=org)
        if sub.stripe_customer_id:
            return sub.stripe_customer_id

        stripe.api_key = _api_key()
        customer = stripe.Customer.create(
            name=org.name,
            email=getattr(org, 'email', '') or '',
            metadata={'org_id': str(org.id), 'org_slug': org.slug},
        )
        sub.stripe_customer_id = customer.id
        sub.save(update_fields=['stripe_customer_id', 'updated_at'])
        return customer.id

    @classmethod
    def create_checkout_session(cls, org, plan: str, success_url: str, cancel_url: str) -> str:
        """Create a Stripe Checkout Session and return the redirect URL."""
        price_id = _price_id(plan)
        if not price_id:
            raise ValueError(f"No Stripe price configured for plan '{plan}'")

        stripe.api_key = _api_key()
        customer_id = cls.get_or_create_customer(org)

        from apps.core.circuit_breaker import stripe_circuit
        session_params = dict(
            customer=customer_id,
            mode='subscription',
            line_items=[{'price': price_id, 'quantity': 1}],
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={'org_id': str(org.id), 'plan': plan},
            subscription_data={'metadata': {'org_id': str(org.id), 'plan': plan}},
            allow_promotion_codes=True,
        )
        session = stripe_circuit.call(
            stripe.checkout.Session.create,
            **session_params,
            fallback=None,
        )
        if session is None:
            raise BillingUnavailableError('Stripe is temporarily unavailable. Please try again shortly.')
        return session.url

    @classmethod
    def construct_webhook_event(cls, payload: bytes, sig_header: str):
        from apps.config.services import SystemConfigService
        webhook_secret = SystemConfigService.get('stripe_webhook_secret', '')
        if not webhook_secret:                # an unsigned event could hand out a paid plan
            raise WebhookNotConfigured('stripe_webhook_secret is not configured')
        return stripe.Webhook.construct_event(payload, sig_header, webhook_secret)

    @classmethod
    def handle_checkout_completed(cls, session: dict) -> None:
        """checkout.session.completed and checkout.session.async_payment_succeeded."""
        org_id   = session.get('metadata', {}).get('org_id')
        plan     = session.get('metadata', {}).get('plan')
        sub_id   = session.get('subscription', '')
        customer = session.get('customer', '')
        if not org_id or plan not in _PLAN_PRICE_KEY:
            return
        if session.get('payment_status') not in PAID_SESSION:            # QA-BE-011: not paid (yet)
            logger.info('StripeService: checkout for org %s completed unpaid (%s); plan waits for payment',
                        org_id, session.get('payment_status'))
            return
        cls._activate_plan(org_id, plan, sub_id, customer, 'active')

    @classmethod
    def handle_subscription_updated(cls, subscription: dict) -> None:
        org_id = subscription.get('metadata', {}).get('org_id')
        status = subscription.get('status', '')
        sub_id = subscription.get('id', '')
        customer = subscription.get('customer', '')
        period_end = subscription.get('current_period_end')
        cancel_at  = subscription.get('cancel_at_period_end', False)
        if not org_id:
            return
        if status in ENDED_STATUSES:                                       # QA-BE-010
            cls._downgrade_to_trial(org_id, sub_id)
            return
        plan = _subscription_plan(subscription)                            # QA-BE-013
        if status in GRANTING_STATUSES and plan:
            cls._activate_plan(org_id, plan, sub_id, customer, status,
                               period_end=period_end, cancel_at_period_end=cancel_at)
            return
        cls._record_status(org_id, sub_id, customer, status, period_end, cancel_at)   # incomplete, past_due

    @classmethod
    def handle_subscription_deleted(cls, subscription: dict) -> None:
        org_id = subscription.get('metadata', {}).get('org_id')
        sub_id = subscription.get('id', '')
        if not org_id:
            return
        cls._downgrade_to_trial(org_id, sub_id)

    @classmethod
    def handle_payment_failed(cls, invoice: dict) -> None:
        customer_id = invoice.get('customer', '')
        if not customer_id:
            return
        try:
            from apps.billing.models import OrgSubscription
            sub = OrgSubscription.objects.select_related('organization').get(
                stripe_customer_id=customer_id
            )
            sub.status = OrgSubscription.Status.PAST_DUE
            sub.save(update_fields=['status', 'updated_at'])
            # Notify org admin via WhatsApp
            admin = sub.organization.owner
            if admin and getattr(admin, 'phone', ''):
                from apps.notifications.services import notify_user        # KI-150: never raises
                notify_user(
                    admin,
                    title='Payment failed',
                    message=(
                        f"⚠️ Your RealTron AI subscription payment failed. "
                        f"Please update your payment method to keep your {sub.plan.title()} plan active."
                    ),
                    event='billing.payment_failed', path=f'/w/{sub.organization_id}/billing',
                    organization=sub.organization,
                )
        except OrgSubscription.DoesNotExist:
            pass

    # ── Internal helpers ───────────────────────────────────────────────────────

    @classmethod
    @transaction.atomic
    def _activate_plan(cls, org_id: str, plan: str, sub_id: str, customer_id: str,
                       status: str, period_end=None, cancel_at_period_end: bool = False) -> None:
        from apps.billing.models import OrgSubscription
        from apps.organizations.models import Organization
        from datetime import datetime, timezone

        try:
            org = Organization.objects.select_for_update(no_key=True).get(id=org_id)
        except Organization.DoesNotExist:
            logger.error('StripeService._activate_plan: org %s not found', org_id)
            return

        sub, _ = OrgSubscription.objects.get_or_create(organization=org)
        sub.stripe_subscription_id = sub_id
        sub.stripe_customer_id     = customer_id or sub.stripe_customer_id
        sub.plan                   = plan
        sub.status                 = status
        sub.cancel_at_period_end   = cancel_at_period_end
        if period_end:
            sub.current_period_end = datetime.fromtimestamp(period_end, tz=timezone.utc)
        sub.save()

        was_trial = org.plan == 'trial'

        # Sync plan onto the Organization itself
        org.plan = plan
        org.save(update_fields=['plan', 'updated_at'])
        logger.info('StripeService: org %s upgraded to %s (%s)', org_id, plan, status)

        # Queue provisioning when moving out of trial
        if was_trial and plan != 'trial' and org.operational_mode == 'sandbox':
            from apps.whatsapp.tasks import request_provisioning
            request_provisioning(org)
            logger.info('StripeService: requested provisioning for org %s', org_id)

    @classmethod
    def _record_status(cls, org_id, sub_id, customer_id, status, period_end, cancel_at_period_end) -> None:
        """Keep the subscription row in step without granting or removing the plan (QA-BE-010)."""
        from datetime import datetime, timezone
        from apps.billing.models import OrgSubscription
        from apps.organizations.models import Organization
        org = Organization.objects.filter(pk=org_id).first()
        if org is None:
            return
        sub, _ = OrgSubscription.objects.get_or_create(organization=org)
        if sub.stripe_subscription_id and sub.stripe_subscription_id != sub_id:
            return                    # another subscription is the org's current one: leave it alone
        sub.stripe_subscription_id = sub_id
        sub.stripe_customer_id = customer_id or sub.stripe_customer_id
        sub.status = status[:20]
        sub.cancel_at_period_end = cancel_at_period_end
        if period_end:
            sub.current_period_end = datetime.fromtimestamp(period_end, tz=timezone.utc)
        sub.save()
        logger.info('StripeService: org %s subscription %s is %s (plan unchanged)', org_id, sub_id, status)

    @classmethod
    def _downgrade_to_trial(cls, org_id: str, sub_id: str) -> None:
        from apps.billing.models import OrgSubscription
        from apps.organizations.models import Organization

        try:
            org = Organization.objects.get(id=org_id)
        except Organization.DoesNotExist:
            return
        current = OrgSubscription.objects.filter(organization=org).values_list('stripe_subscription_id', flat=True).first()
        if current and sub_id and current != sub_id:
            # QA-BE-013: an older subscription ended (e.g. an abandoned checkout expiring) while the org pays
            # for a newer one: the plan stays.
            logger.info('StripeService: org %s: ended subscription %s is not the current %s', org_id, sub_id, current)
            return

        OrgSubscription.objects.filter(organization=org).update(
            plan='trial', status=OrgSubscription.Status.CANCELLED,
            stripe_subscription_id='',
        )
        org.plan = 'trial'
        org.save(update_fields=['plan', 'updated_at'])
        logger.info('StripeService: org %s downgraded to trial', org_id)
