import logging

from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import ApiError
from apps.core.webhooks import counted, mark

from . import openapi as API

logger = logging.getLogger(__name__)

_UPGRADEABLE_PLANS = {'basic', 'professional', 'enterprise'}


def _safe_origin(request) -> str | None:
    """
    Return a validated origin for use in redirect URLs.
    Prevents open-redirect attacks via a crafted Origin header.
    Returns None when the origin is not in ALLOWED_FRONTEND_ORIGINS (reject with 400).
    When ALLOWED_FRONTEND_ORIGINS is not configured, always returns FRONTEND_URL.
    """
    from django.conf import settings as _s
    frontend = getattr(_s, 'FRONTEND_URL', 'http://localhost:3000').rstrip('/')
    allowed  = getattr(_s, 'ALLOWED_FRONTEND_ORIGINS', [])
    origin   = request.headers.get('Origin', frontend)
    if not allowed:
        return frontend
    return origin if origin in allowed else None


PLAN_ORDER = ('trial', 'basic', 'professional', 'enterprise')


def _currencies() -> list[str]:
    """Every market's currency (the default market's first) plus USD."""
    from apps.markets.registry import MARKET_REGISTRY
    from apps.markets.services import default_currency
    out = [default_currency()]
    for cur in [cfg.currency for cfg in MARKET_REGISTRY.values()] + ['USD']:
        if cur not in out:
            out.append(cur)
    return out


def plan_catalogue() -> list[dict]:
    """
    FBG-010 (owner 2026-12-02): plans from the plan enum, limits from ``limits.limits_for`` (env
    overrides) and prices from ``PLAN_PRICES_JSON``; ``amount: null`` = price to be announced.
    ``stripe`` says whether online checkout is configured for that currency (else staff invoice it).
    """
    from django.conf import settings
    from apps.organizations.models import Organization
    from .limits import limits_for
    names = dict(Organization.Plan.choices)
    from apps.markets.services import default_currency
    prices = getattr(settings, 'PLAN_PRICES', {}) or {}
    currencies, base = _currencies(), default_currency()
    out = []
    for code in PLAN_ORDER:
        rows = []
        for cur in currencies:
            amount = (prices.get(code) or {}).get(cur)
            suffix = '' if cur == base else f'_{cur}'      # the unsuffixed price is the default currency's
            price_id = getattr(settings, f'STRIPE_PRICE_{code.upper()}{suffix}', '') if code != 'trial' else ''
            if amount is not None or price_id:
                rows.append({'currency': cur, 'amount': amount, 'interval': 'month', 'stripe': bool(price_id)})
        out.append({'code': code, 'name': names.get(code, code.title()), 'limits': limits_for(code),
                    'prices': rows, 'upgradeable': code in _UPGRADEABLE_PLANS,
                    'contact_sales': code == 'enterprise'})
    return out


class BillingPlansView(APIView):
    """GET /billing/plans/ — the plan catalogue (public, cacheable); ``current_plan`` for an org's admins."""
    permission_classes = [AllowAny]

    @extend_schema(responses={200: OpenApiResponse(description='{results: [...], current_plan}')})
    def get(self, request):
        current = None
        if request.user and request.user.is_authenticated:
            org = _billing_org(request.user)
            current = getattr(org, 'plan', None)
        resp = Response({'results': plan_catalogue(), 'current_plan': current})
        resp['Cache-Control'] = 'private, max-age=300' if current else 'public, max-age=300'
        return resp


def _billing_org(user):
    """FBG-010/002: the organization whose billing the caller reads (owner/org admin or legacy developer)."""
    from apps.core.scope import ADMINS, org_role
    org, role = org_role(user)
    return org if role in ADMINS else None


class BillingUsageView(APIView):
    permission_classes = [IsAuthenticated]

    @API.usage
    def get(self, request):
        user = request.user
        if user.role == 'admin':
            return Response({'plan': 'enterprise', 'usage': {}, 'limits': {}})
        from apps.core.scope import ADMINS, org_role
        org, role = org_role(user)
        if role not in ADMINS:                            # billing is management, not a report (T-1031b)
            return Response({'detail': 'Forbidden.'}, status=403)
        if org is None:
            return Response({'detail': 'No organization linked to this account.'}, status=404)

        from .usage import plan_usage
        from .manual import gateway_for, open_request, request_payload
        from .models import OrgSubscription
        # UX-J11: how this organization pays, whether there is a subscription to manage, and its open
        # invoice request (additive; Home reads the same answer).
        sub = OrgSubscription.objects.filter(organization=org).only('stripe_subscription_id').first()
        return Response({**plan_usage(org), 'gateway': gateway_for(org, ''),
                         'has_subscription': bool(sub and sub.stripe_subscription_id),
                         'invoice_request': request_payload(open_request(org))})


class InvoiceRequestView(APIView):
    """UX-J11: ``DELETE billing/invoice-request/`` withdraws the organization's open invoice request
    (owner/org admin). 204; 404 ``billing.no_request`` when none is open."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={204: None, 403: OpenApiResponse(description='billing.forbidden'),
                              404: OpenApiResponse(description='billing.no_request')})
    def delete(self, request):
        from .manual import withdraw_request
        org = _billing_admin_org(request.user)
        if not withdraw_request(org, by=request.user):
            raise ApiError('There is no open invoice request.', 'billing.no_request', 404)
        return Response(status=204)


def _billing_admin_org(user):
    """FBG-170: the organization the caller manages billing for (owner/org admin by membership, or a
    legacy developer's own); refuses everyone else with a coded 403."""
    org = _billing_org(user)
    if org is None:
        raise ApiError('Only organization owners and admins can manage billing.', 'billing.forbidden', 403)
    return org


def _billing_return_base(request, org) -> str:
    """FBG-170: Stripe sends the payer back to the workspace billing screen (SCR-ORG-110…112)."""
    origin = _safe_origin(request)
    if origin is None:
        raise ApiError('Origin not allowed.', 'billing.origin_not_allowed', 400)
    return f'{origin}/w/{org.pk}/billing'


def _provider_error(where: str, exc: Exception):
    logger.error('Billing %s failed: %s', where, exc)
    return ApiError('Payment provider error. Please try again.', 'billing.provider_error', 502)


def _stripe_customer(org):
    """``(stripe module, customer id)`` for the org's Stripe subscription, or ``(None, None)``."""
    from django.conf import settings as _settings
    from .gateway import _cfg
    from .models import OrgSubscription
    secret_key = _cfg('stripe_secret_key') or getattr(_settings, 'STRIPE_SECRET_KEY', '')
    customer = (OrgSubscription.objects.filter(organization=org)
                .values_list('stripe_customer_id', flat=True).first())
    if not secret_key or not customer:
        return None, None
    import stripe as _stripe
    _stripe.api_key = secret_key
    return _stripe, customer


class BillingCheckoutView(APIView):
    permission_classes = [IsAuthenticated]

    @API.checkout
    def post(self, request):
        org = _billing_admin_org(request.user)

        from apps.core.body import text
        plan = text(request.data, 'plan')                           # QA-BE-009
        if plan not in _UPGRADEABLE_PLANS:
            raise ApiError(f"Invalid plan '{plan}'.", 'billing.invalid_plan', 400)

        base = _billing_return_base(request, org)
        success_url = f'{base}/success?plan={plan}'
        cancel_url = f'{base}?checkout=cancelled'      # UX-J11: the page says nothing was charged

        try:
            from .gateway import BillingGatewayDispatcher
            checkout_url = BillingGatewayDispatcher.create_checkout(org, plan, success_url, cancel_url)
        except ValueError as exc:
            raise ApiError(str(exc), 'billing.not_configured', 400)
        except Exception as exc:
            raise _provider_error('checkout creation', exc)

        if checkout_url is None:
            # Paid by invoice (T-5107): staff record the payment, which starts the plan.
            from .manual import invoice_terms, request_invoice
            return Response(invoice_terms(org, plan, request_invoice(org, plan, by=request.user)))

        return Response({'checkout_url': checkout_url})


@method_decorator(csrf_exempt, name='dispatch')
@API.webhook
class StripeWebhookView(APIView):
    authentication_classes = []
    permission_classes      = []

    @counted('stripe')
    def post(self, request):
        payload    = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE', '')

        try:
            from .stripe_service import StripeService, WebhookNotConfigured
            event = StripeService.construct_webhook_event(payload, sig_header)
        except Exception as exc:
            logger.warning('Stripe webhook signature verification failed: %s', exc)
            mark(request, 'unconfigured' if isinstance(exc, WebhookNotConfigured) else 'invalid_sig')
            return Response({'detail': 'Invalid signature.'}, status=400)

        # Idempotency guard: skip already-processed events. QA-BE-056: the "processed" row and what the event does
        # are saved together (as KI-157 did for the other gateways): a web process killed in between left the row,
        # and Stripe's retry was skipped as a duplicate: paid, no plan.
        from .models import WebhookEvent
        event_type = event.type
        obj        = event.data.object

        try:
            with transaction.atomic():
                _, created = WebhookEvent.objects.get_or_create(gateway='stripe', event_id=event.id)
                if created:
                    self._handle(event_type, obj)
        except Exception as exc:
            logger.error('Stripe webhook handler error event=%s: %s', event_type, exc)
            return Response({'detail': 'Handler error.'}, status=500)                     # Stripe's retry must run
        if not created:
            logger.info('Stripe webhook: duplicate event %s — skipping', event.id)
            mark(request, 'duplicate')
        return Response({'received': True})

    @staticmethod
    def _handle(event_type, obj) -> None:
        from .stripe_service import StripeService, as_dict
        if event_type in ('checkout.session.completed', 'checkout.session.async_payment_succeeded'):
            StripeService.handle_checkout_completed(as_dict(obj))           # QA-BE-011: paid sessions only
        elif event_type in ('customer.subscription.updated', 'customer.subscription.created'):
            StripeService.handle_subscription_updated(as_dict(obj))
        elif event_type == 'customer.subscription.deleted':
            StripeService.handle_subscription_deleted(as_dict(obj))
        elif event_type == 'invoice.payment_failed':
            StripeService.handle_payment_failed(as_dict(obj))
        else:
            logger.debug('Stripe webhook: unhandled event type %s', event_type)


class OrgPaymentSettingsView(APIView):
    """
    GET  /billing/payment-settings/ — the organization's deal-lock gateway config
    PATCH /billing/payment-settings/ — update it (secrets write-only)

    FBG-172: owners and org admins of the organization the request names (membership), or a legacy
    developer's own organization — the same rule as billing (FBG-170). Others: 403
    ``payment_settings.forbidden``. Choices are validated (``payment_settings.invalid``).
    """
    permission_classes = [IsAuthenticated]

    _SENSITIVE = {'safepay_secret_key', 'bsecure_client_secret'}
    _FIELDS = [
        'gateway',
        'safepay_merchant_key', 'safepay_secret_key', 'safepay_environment',
        'bsecure_client_id', 'bsecure_client_secret', 'bsecure_environment',
        'jazzcash_number', 'easypaisa_number',
        'bank_account_number', 'bank_account_name',
    ]
    _ENVIRONMENTS = ('sandbox', 'production')

    def _settings(self, request):
        from apps.organizations.models import OrgPaymentSettings
        org = _billing_org(request.user)
        if org is None:
            raise ApiError('Only organization owners and admins can manage payment settings.',
                           'payment_settings.forbidden', 403)
        ps, _ = OrgPaymentSettings.objects.get_or_create(organization=org)
        return ps

    def _payload(self, ps):
        data = {}
        for f in self._FIELDS:
            val = getattr(ps, f, '')
            data[f] = ('__configured__' if val else '') if f in self._SENSITIVE else val
        return data

    @API.payment_settings
    def get(self, request):
        return Response(self._payload(self._settings(request)))

    @API.payment_settings_update
    def patch(self, request):
        from apps.organizations.models import OrgPaymentSettings
        ps = self._settings(request)
        update_fields = []
        for key, val in request.data.items():
            if key not in self._FIELDS:
                continue
            if val is None:
                val = ''
            if not isinstance(val, str):
                raise ApiError(f'{key} must be text.', 'payment_settings.invalid', 400)
            val = val.strip()
            # Don't clear sensitive fields if sent blank (means "keep existing")
            if key in self._SENSITIVE and val == '':
                continue
            if key == 'gateway' and val not in OrgPaymentSettings.Gateway.values:
                raise ApiError('Unknown gateway.', 'payment_settings.invalid', 400)
            if key.endswith('_environment') and val not in self._ENVIRONMENTS:
                raise ApiError('Environment must be sandbox or production.', 'payment_settings.invalid', 400)
            max_length = getattr(OrgPaymentSettings._meta.get_field(key), 'max_length', None)
            if max_length and len(val) > max_length:
                raise ApiError(f'{key} is too long.', 'payment_settings.invalid', 400)
            setattr(ps, key, val)
            update_fields.append(key)

        if update_fields:
            update_fields.append('updated_at')
            ps.save(update_fields=update_fields)

        return Response({'saved': True})


def _activate_paid_order(request, gateway: str, order_id: str) -> None:
    """
    Start the plan of a paid Safepay / bSecure order, once. KI-157: the "processed" row and the plan are
    saved together, so when activation fails the gateway's next delivery runs it again (before, the row
    stayed and the retry was skipped: paid, no plan).
    """
    from .gateway import activate_from_order
    from .models import WebhookEvent
    with transaction.atomic():
        _, created = WebhookEvent.objects.get_or_create(gateway=gateway, event_id=order_id)
        if not created:
            logger.info('%s billing webhook: duplicate order %s — skipping', gateway, order_id)
            mark(request, 'duplicate')
        elif not activate_from_order(order_id):
            logger.error('%s billing webhook: paid order %s matches no organization or plan', gateway, order_id)
            mark(request, 'unmatched')
            transaction.set_rollback(True)              # a later delivery may match


@method_decorator(csrf_exempt, name='dispatch')
@API.webhook
class SafepayBillingWebhookView(APIView):
    """Handles Safepay payment.success events for SaaS plan activation."""
    authentication_classes = []
    permission_classes      = []

    @counted('safepay')
    def post(self, request):
        import hmac, hashlib
        from apps.config.services import SystemConfigService

        secret_key = SystemConfigService.get('safepay_secret_key', default='')
        payload    = request.body

        # Verify Safepay HMAC signature (X-SFPY-SIGNATURE header) — always required
        sig = request.META.get('HTTP_X_SFPY_SIGNATURE', '')
        if not secret_key:
            logger.warning('Safepay billing webhook: safepay_secret_key not configured; rejecting')
            mark(request, 'unconfigured')
            return Response({'detail': 'Webhook not configured.'}, status=400)
        if not sig:
            logger.warning('Safepay billing webhook: missing X-SFPY-SIGNATURE header')
            mark(request, 'invalid_sig')
            return Response({'detail': 'Missing signature.'}, status=400)
        expected = hmac.new(secret_key.encode(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            logger.warning('Safepay billing webhook: invalid signature')
            mark(request, 'invalid_sig')
            return Response({'detail': 'Invalid signature.'}, status=400)

        try:
            data     = request.data
            event    = data.get('event', '')
            order_id = (data.get('data') or {}).get('tracker', {}).get('merchant_order_id') or data.get('order_id', '')
        except Exception as exc:
            logger.warning('Safepay billing webhook: bad payload: %s', exc)
            return Response({'detail': 'Bad payload.'}, status=400)

        if event == 'payment.success' and order_id and order_id.startswith('billing-'):
            _activate_paid_order(request, 'safepay', order_id)

        return Response({'received': True})


@method_decorator(csrf_exempt, name='dispatch')
@API.webhook
class BSecureBillingWebhookView(APIView):
    """Handles bSecure order.completed events for SaaS plan activation."""
    authentication_classes = []
    permission_classes      = []

    @counted('bsecure')
    def post(self, request):
        import hmac, hashlib
        from apps.config.services import SystemConfigService

        secret_key = SystemConfigService.get('bsecure_client_secret', default='')
        payload    = request.body
        sig        = request.META.get('HTTP_X_BSECURE_SIGNATURE', '')

        if not secret_key:
            logger.warning('bSecure billing webhook: bsecure_client_secret not configured; rejecting')
            mark(request, 'unconfigured')
            return Response({'detail': 'Webhook not configured.'}, status=400)
        if not sig:
            logger.warning('bSecure billing webhook: missing X-bSecure-Signature header')
            mark(request, 'invalid_sig')
            return Response({'detail': 'Missing signature.'}, status=400)
        expected = hmac.new(secret_key.encode(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            logger.warning('bSecure billing webhook: invalid signature')
            mark(request, 'invalid_sig')
            return Response({'detail': 'Invalid signature.'}, status=400)

        try:
            data     = request.data
            status   = data.get('status', '')
            order_id = data.get('order_ref') or data.get('order_id', '')
        except Exception as exc:
            logger.warning('bSecure billing webhook: bad payload: %s', exc)
            return Response({'detail': 'Bad payload.'}, status=400)

        if status in ('completed', 'COMPLETED') and order_id and order_id.startswith('billing-'):
            _activate_paid_order(request, 'bsecure', order_id)

        return Response({'received': True})


class BillingPortalView(APIView):
    """POST /billing/portal/ — a Stripe Customer Portal session; returns to the workspace billing screen."""
    permission_classes = [IsAuthenticated]

    @API.portal
    def post(self, request):
        org = _billing_admin_org(request.user)
        stripe, customer = _stripe_customer(org)
        if stripe is None:
            raise ApiError('This organization has no Stripe subscription to manage.', 'billing.no_subscription', 400)
        base = _billing_return_base(request, org)
        try:
            session = stripe.billing_portal.Session.create(customer=customer, return_url=base)
        except Exception as exc:
            raise _provider_error('portal session', exc)
        return Response({'url': session.url})


class BillingInvoiceView(APIView):
    """GET /billing/invoices/ — the org's plan payments: invoices recorded by staff (PK) and the 20 most
    recent Stripe invoices, newest first (FBG-170)."""
    permission_classes = [IsAuthenticated]

    @API.invoices
    def get(self, request):
        from .models import ManualInvoice
        org = _billing_admin_org(request.user)

        rows = [{
            'id': str(inv.pk), 'source': 'manual', 'number': inv.reference, 'plan': inv.plan,
            'amount_due': _minor(inv.amount), 'amount_paid': _minor(inv.amount), 'currency': inv.currency,
            'status': 'paid', 'created': int(inv.paid_at.timestamp()),
            'period_start': inv.period_start.isoformat(), 'period_end': inv.period_end.isoformat(),
            'hosted_invoice_url': None, 'invoice_pdf': None,
        } for inv in ManualInvoice.objects.filter(organization=org).order_by('-paid_at')[:50]]

        stripe, customer = _stripe_customer(org)
        if stripe is not None:
            try:
                invoices = stripe.Invoice.list(customer=customer, limit=20)
            except Exception as exc:
                raise _provider_error('invoice list', exc)
            rows += [{
                'id': inv.id, 'source': 'stripe', 'number': inv.number, 'plan': None,
                'amount_due': inv.amount_due, 'amount_paid': inv.amount_paid,
                'currency': (inv.currency or '').upper(), 'status': inv.status, 'created': inv.created,
                'period_start': None, 'period_end': None,
                'hosted_invoice_url': inv.hosted_invoice_url, 'invoice_pdf': inv.invoice_pdf,
            } for inv in invoices.data]

        rows.sort(key=lambda r: r['created'], reverse=True)
        return Response({'invoices': rows})


def _minor(amount) -> int:
    """A decimal amount in minor units, as Stripe reports them."""
    from decimal import ROUND_HALF_UP, Decimal
    return int((Decimal(amount) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
