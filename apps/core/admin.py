from django.contrib import admin

from .models import AuditLog, CookieConsent, Currency, DataRequest, MarketplaceSettings, TaxRule

admin.site.site_header = "Codexa administration"
admin.site.site_title = "Codexa admin"
admin.site.index_title = "Marketplace management"


@admin.register(MarketplaceSettings)
class MarketplaceSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not MarketplaceSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Currency)
class CurrencyAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "symbol", "rate_to_base", "markup_percent", "auto_update", "rate_updated_at", "is_active")
    list_editable = ("rate_to_base", "markup_percent", "auto_update", "is_active")
    actions = ["sync_now"]

    @admin.action(description="Sync rates from feed now")
    def sync_now(self, request, qs):
        from django.contrib import messages

        from .tasks import sync_exchange_rates

        try:
            r = sync_exchange_rates()
            messages.success(request, f"Updated {len(r['updated'])}, skipped {len(r['skipped'])}.")
        except Exception as e:  # noqa: BLE001
            messages.error(request, f"Rate sync failed: {e}")


@admin.register(TaxRule)
class TaxRuleAdmin(admin.ModelAdmin):
    list_display = ("country", "region", "name", "rate", "is_inclusive", "is_active")
    list_filter = ("country", "is_active")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "target_repr", "ip_address")
    list_filter = ("action",)
    search_fields = ("action", "target_repr", "actor__email", "ip_address")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DataRequest)
class DataRequestAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "status", "created_at", "completed_at")
    list_filter = ("kind", "status")


admin.site.register(CookieConsent)
