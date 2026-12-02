from django.urls import path
from . import admin_views as BA
from .views import (
    BillingUsageView, BillingPlansView,
    BillingCheckoutView,
    BillingPortalView,
    BillingInvoiceView,
    OrgPaymentSettingsView,
    StripeWebhookView,
    SafepayBillingWebhookView,
    BSecureBillingWebhookView,
)

urlpatterns = [
    # FBG-040: billing admin
    path('admin/invoices/', BA.InvoiceListView.as_view(), name='billing-admin-invoices'),
    path('admin/invoices/<uuid:pk>/', BA.InvoiceDetailView.as_view(), name='billing-admin-invoice'),
    path('admin/organizations/<uuid:pk>/', BA.OrgBillingStateView.as_view(), name='billing-admin-org'),
    path('plans/',             BillingPlansView.as_view(),            name='billing-plans'),   # FBG-010
    path('usage/',             BillingUsageView.as_view(),           name='billing-usage'),
    path('checkout/',          BillingCheckoutView.as_view(),         name='billing-checkout'),
    path('portal/',            BillingPortalView.as_view(),           name='billing-portal'),
    path('invoices/',          BillingInvoiceView.as_view(),          name='billing-invoices'),
    path('payment-settings/',  OrgPaymentSettingsView.as_view(),      name='billing-payment-settings'),
    path('webhook/stripe/',    StripeWebhookView.as_view(),           name='stripe-webhook'),
    path('webhook/safepay/',   SafepayBillingWebhookView.as_view(),   name='safepay-billing-webhook'),
    path('webhook/bsecure/',   BSecureBillingWebhookView.as_view(),   name='bsecure-billing-webhook'),
]
