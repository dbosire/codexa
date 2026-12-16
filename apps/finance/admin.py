from django.contrib import admin, messages

from apps.core.utils import audit

from . import services
from .models import CommissionRule, JournalEntry, JournalLine, LedgerAccount, PayoutMethod, VendorEarning, Withdrawal


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "type", "balance_display")
    search_fields = ("code", "name")

    @admin.display(description="Balance")
    def balance_display(self, obj):
        return obj.balance()


class LineInline(admin.TabularInline):
    model = JournalLine
    extra = 0
    can_delete = False
    readonly_fields = ("account", "debit", "credit", "memo")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(JournalEntry)
class JournalEntryAdmin(ReadOnlyAdmin):
    list_display = ("reference", "kind", "description", "order", "created_at")
    list_filter = ("kind",)
    search_fields = ("reference", "description", "order__number")
    inlines = [LineInline]

    def has_add_permission(self, request):
        return False


@admin.register(CommissionRule)
class CommissionRuleAdmin(admin.ModelAdmin):
    list_display = ("name", "scope", "vendor", "category", "rate", "is_active", "starts_at", "ends_at")
    list_filter = ("scope", "is_active")
    list_editable = ("rate", "is_active")


@admin.register(VendorEarning)
class VendorEarningAdmin(ReadOnlyAdmin):
    list_display = ("order_item", "vendor", "gross", "commission", "net", "adjustments", "status", "available_at")
    list_filter = ("status",)
    search_fields = ("vendor__store_name", "order_item__order__number")


@admin.register(Withdrawal)
class WithdrawalAdmin(admin.ModelAdmin):
    list_display = ("reference", "vendor", "affiliate", "amount", "fee", "amount_payout", "payout_currency", "method", "is_automatic", "status", "created_at")
    list_filter = ("status", "method", "is_automatic")
    search_fields = ("reference", "vendor__store_name")
    readonly_fields = ("reference", "vendor", "affiliate", "amount", "fee", "amount_payout", "is_automatic", "destination", "processed_by", "processed_at")
    actions = ["approve", "mark_paid", "reject", "send_automated"]

    @admin.action(description="Approve")
    def approve(self, request, qs):
        qs.filter(status="requested").update(status="approved")

    @admin.action(description="Mark as paid (manual transfer done)")
    def mark_paid(self, request, qs):
        for w in qs.exclude(status__in=["paid", "rejected"]):
            services.mark_withdrawal_paid(w, request.user)
            audit("withdrawal.paid", request=request, target=w)
        messages.success(request, "Marked paid and posted to ledger.")

    @admin.action(description="Reject (returns funds to available balance)")
    def reject(self, request, qs):
        for w in qs.filter(status__in=["requested", "approved"]):
            services.reject_withdrawal(w, request.user, "Rejected by finance")
            audit("withdrawal.rejected", request=request, target=w)

    @admin.action(description="Send automated payout (methods with an API, e.g. M-Pesa B2C)")
    def send_automated(self, request, qs):
        for w in qs.filter(status="approved"):
            try:
                services.process_automated_payout(w, request.user)
            except Exception as e:  # noqa: BLE001
                messages.error(request, f"{w.reference}: {e}")


@admin.register(PayoutMethod)
class PayoutMethodAdmin(admin.ModelAdmin):
    """Enable/disable the payout channels vendors can choose, and set their fees and limits."""

    list_display = ("name", "code", "is_enabled", "currencies", "fee_percent", "fee_fixed", "min_withdrawal", "max_withdrawal", "processing_time", "supports_automatic", "vendors_using", "order")
    list_editable = ("is_enabled", "fee_percent", "fee_fixed", "min_withdrawal", "max_withdrawal", "order")
    list_filter = ("is_enabled", "supports_automatic")

    @admin.display(description="Vendors using")
    def vendors_using(self, obj):
        from apps.vendors.models import VendorProfile

        return VendorProfile.objects.filter(payout_method=obj.code).count()

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and "is_enabled" in form.changed_data and not obj.is_enabled:
            n = self.vendors_using(obj)
            if n:
                messages.warning(request, f"{n} vendor(s) use {obj.name}. They'll be asked to pick another method before their next payout.")