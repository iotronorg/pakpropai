"""
OpenAPI descriptions of the billing endpoints (T-1091, KI-037).

Plain ``APIView``s answering with hand-built dicts; these describe them for the
schema only. Keep them in step with ``views.py``. Gateway callbacks (Stripe,
Safepay, bSecure) are signed server-to-server calls, not part of the client API.
"""
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description='Refused; `detail` and `error_info` (ADR-017)')

webhook = extend_schema(exclude=True)


def _meter(name, **extra):
    """The serializer class of one meter."""
    return type(inline_serializer(name, {'used': s.IntegerField(),
                                    'limit': s.IntegerField(allow_null=True, help_text='Null: unlimited'),
                                    'remaining': s.IntegerField(allow_null=True, help_text='Null: unlimited'), **extra}))


# Shared by two endpoints, so one class each (FBG-168): an inline serializer per use would clash by name.
class BillingPlanLimits(s.Serializer):
    max_agents = s.IntegerField(allow_null=True, required=False, help_text='Null: unlimited')
    max_inventory = s.IntegerField(allow_null=True, required=False, help_text='Null: unlimited')
    monthly_wa_tokens = s.IntegerField(allow_null=True, required=False, help_text='Null: unlimited')


class BillingUsageMeters(s.Serializer):
    agents = _meter('BillingMeterAgents')(required=False)
    inventory = _meter('BillingMeterInventory')(required=False)
    wa_tokens = _meter('BillingMeterWaTokens', period=s.CharField(help_text='YYYY-MM'))(required=False)


usage = extend_schema(responses={200: inline_serializer('BillingUsage', {
    'plan': s.CharField(), 'limits': BillingPlanLimits(help_text='Empty for platform admins'),
    'usage': BillingUsageMeters(help_text='Empty for platform admins'),
    # UX-J11 (additive): how the organization pays, whether a Stripe subscription exists, its open invoice request
    'gateway': s.CharField(required=False, help_text='stripe | manual | safepay | bsecure'),
    'has_subscription': s.BooleanField(required=False),
    'invoice_request': inline_serializer('BillingInvoiceRequest', {
        'id': s.UUIDField(), 'plan': s.CharField(), 'status': s.CharField(), 'requested_at': s.DateTimeField(),
        'requested_by_name': s.CharField(allow_null=True)}, required=False, allow_null=True)}),
    403: ERROR, 404: ERROR})
checkout = extend_schema(
    request=inline_serializer('BillingCheckoutRequest', {'plan': s.CharField()}),
    responses={200: inline_serializer('BillingCheckout', {
        'checkout_url': s.URLField(allow_null=True),
        'manual': s.BooleanField(required=False, help_text='True when the plan is changed offline by an admin'),
        'plan': s.CharField(required=False), 'currency': s.CharField(required=False),
        'amount': s.IntegerField(required=False, allow_null=True, help_text='Catalogue price; null = to be announced'),
        'request': s.DictField(required=False, help_text='UX-J11: the open invoice request')}),
        400: ERROR, 403: ERROR, 502: ERROR},
    description='Organization owners and org admins (FBG-170). Stripe returns to `/w/{org}/billing/success?plan=` '
                '(cancel: `/w/{org}/billing?checkout=cancelled`). Codes: `billing.forbidden` 403, `billing.invalid_plan`, '
                '`billing.not_configured`, `billing.origin_not_allowed` 400, `billing.provider_error` 502.')
portal = extend_schema(request=None, responses={200: inline_serializer('BillingPortal', {'url': s.URLField()}),
                                                400: ERROR, 403: ERROR, 502: ERROR},
                       description='A Stripe customer-portal session for the organization\'s subscription; returns to '
                                   '`/w/{org}/billing`. Owners and org admins. Codes: `billing.forbidden` 403, '
                                   '`billing.no_subscription` 400, `billing.provider_error` 502.')
invoices = extend_schema(responses={200: inline_serializer('BillingInvoices', {
    'invoices': inline_serializer('BillingInvoice', {
        'id': s.CharField(),
        'source': s.ChoiceField(choices=['manual', 'stripe'],
                                help_text='`manual`: a payment recorded by staff (PK invoice); `stripe`: a Stripe invoice'),
        'number': s.CharField(allow_null=True, help_text='Stripe number, or the payment reference'),
        'plan': s.CharField(allow_null=True, help_text='Manual payments only'),
        'amount_due': s.IntegerField(), 'amount_paid': s.IntegerField(), 'currency': s.CharField(),
        'status': s.CharField(help_text='Stripe status; `paid` for manual payments'),
        'created': s.IntegerField(help_text='Unix time (payment time for manual payments)'),
        'period_start': s.DateField(allow_null=True, help_text='Manual payments only'),
        'period_end': s.DateField(allow_null=True, help_text='Manual payments only'),
        'hosted_invoice_url': s.URLField(allow_null=True), 'invoice_pdf': s.URLField(allow_null=True)}, many=True)}),
    403: ERROR, 502: ERROR},
    description='Plan payments, newest first: manual (PK) payments recorded by staff and the 20 most recent Stripe '
                'invoices. Amounts in minor units. Owners and org admins (`billing.forbidden` 403 for others); '
                '`billing.provider_error` 502 when Stripe fails.')
PAYMENT_SETTINGS = {
    name: s.CharField(allow_blank=True, required=False)
    for name in ('gateway', 'safepay_merchant_key', 'safepay_environment', 'bsecure_client_id', 'bsecure_environment',
                 'jazzcash_number', 'easypaisa_number', 'bank_account_number', 'bank_account_name')
}
SECRETS = ('safepay_secret_key', 'bsecure_client_secret')
payment_settings = extend_schema(responses={200: inline_serializer('OrgPaymentSettings', {
    **PAYMENT_SETTINGS, **{n: s.CharField(allow_blank=True, help_text='`__configured__` when set') for n in SECRETS}}),
    403: ERROR},
    description='Deal-lock gateway settings (used only while `feature_deal_lock` is on). Owners and org admins '
                '(`payment_settings.forbidden` 403 for others).')
payment_settings_update = extend_schema(
    request=inline_serializer('OrgPaymentSettingsUpdate', {
        **PAYMENT_SETTINGS, **{n: s.CharField(allow_blank=True, required=False,
                                              help_text='Blank keeps the stored value') for n in SECRETS}}),
    responses={200: inline_serializer('OrgPaymentSettingsSaved', {'saved': s.BooleanField()}), 400: ERROR, 403: ERROR},
    description='Unknown keys are ignored. `gateway` is `safepay`, `bsecure` or `manual`; environments `sandbox` or '
                '`production` (`payment_settings.invalid` 400 otherwise). Owners and org admins only.')
