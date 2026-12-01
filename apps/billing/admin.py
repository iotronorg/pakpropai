from django.contrib import admin, messages

from .manual import InvoiceError, record_invoice
from .models import ManualInvoice


@admin.register(ManualInvoice)
class ManualInvoiceAdmin(admin.ModelAdmin):
    """T-5107: record a plan payment received by invoice (PK). Saving activates the plan."""
    list_display = ('reference', 'organization', 'plan', 'amount', 'currency', 'period_start', 'period_end', 'paid_at')
    list_filter = ('plan', 'currency')
    search_fields = ('reference', 'organization__name')
    raw_id_fields = ('organization',)
    readonly_fields = ('period_start', 'period_end', 'recorded_by', 'created_at')
    fields = ('organization', 'plan', 'amount', 'currency', 'reference', 'paid_at', 'note',
              'period_start', 'period_end', 'recorded_by', 'created_at')

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request, obj)     # invoices are not edited

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        try:
            inv = record_invoice(obj.organization, plan=obj.plan, amount=obj.amount, currency=obj.currency,
                                 reference=obj.reference, by=request.user, note=obj.note, paid_at=obj.paid_at)
        except (InvoiceError, Exception) as exc:  # noqa: BLE001 - shown to the staff member
            messages.error(request, f'Not recorded: {exc}')
            return
        obj.pk, obj._state.adding = inv.pk, False
