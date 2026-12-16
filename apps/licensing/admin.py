from django.contrib import admin

from apps.core.utils import audit

from .models import Licence, LicenceActivation, LicenceEvent, LicenceType, ProductLicenceOption


@admin.register(LicenceType)
class LicenceTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "price_multiplier", "max_activations", "validity_days", "allows_paid_end_product", "is_default", "is_active", "order")
    list_editable = ("order", "is_active")
    prepopulated_fields = {"slug": ("name",)}


class ActivationInline(admin.TabularInline):
    model = LicenceActivation
    extra = 0
    readonly_fields = ("domain", "instance_id", "ip_address", "created_at", "last_verified_at")


class EventInline(admin.TabularInline):
    model = LicenceEvent
    extra = 0
    can_delete = False
    readonly_fields = ("kind", "actor", "ip_address", "data", "created_at")


@admin.register(Licence)
class LicenceAdmin(admin.ModelAdmin):
    list_display = ("key", "product", "licence_type", "buyer_email", "status", "expires_at", "created_at")
    list_filter = ("status", "licence_type")
    search_fields = ("key", "purchase_code", "buyer_email", "product__title")
    readonly_fields = ("key", "purchase_code", "order_item")
    raw_id_fields = ("product", "customer", "subscription")
    inlines = [ActivationInline, EventInline]
    actions = ["revoke", "suspend", "reactivate"]

    def _set(self, request, qs, status, reason):
        for lic in qs:
            lic.set_status(status, reason, actor=request.user)
            audit(f"licence.{status}", request=request, target=lic)

    @admin.action(description="Revoke (fraud / policy violation)")
    def revoke(self, request, qs):
        self._set(request, qs, Licence.Status.REVOKED, "Revoked by administrator")

    @admin.action(description="Suspend")
    def suspend(self, request, qs):
        self._set(request, qs, Licence.Status.SUSPENDED, "Suspended by administrator")

    @admin.action(description="Reactivate")
    def reactivate(self, request, qs):
        self._set(request, qs, Licence.Status.ACTIVE, "Reactivated by administrator")


admin.site.register(ProductLicenceOption)
