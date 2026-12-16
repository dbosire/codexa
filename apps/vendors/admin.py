from django.contrib import admin, messages
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from apps.core.utils import audit
from apps.messaging.services import notify

from .models import VendorDocument, VendorFollow, VendorProfile


def _document_link(d):
    """KYC files live in protected storage: link to the permission-checked viewer, never /media/."""
    if not d.pk or not d.file:
        return "-"
    return format_html('<a href="{}" target="_blank" rel="noopener">View {}</a>', reverse("core:attachment", args=["kyc", d.pk]), d.file.name.rsplit("/", 1)[-1])


class VendorDocumentInline(admin.TabularInline):
    model = VendorDocument
    extra = 0
    fields = ("kind", "document", "status", "notes", "reviewed_by")
    readonly_fields = ("document",)

    def has_add_permission(self, request, obj=None):
        return False  # vendors upload from their dashboard

    @admin.display(description="Document")
    def document(self, d):
        return _document_link(d)


@admin.register(VendorDocument)
class VendorDocumentAdmin(admin.ModelAdmin):
    list_display = ("vendor", "kind", "status", "document")
    list_filter = ("status", "kind")
    search_fields = ("vendor__store_name", "vendor__user__email")
    fields = ("vendor", "kind", "document", "status", "notes", "reviewed_by")
    readonly_fields = ("vendor", "kind", "document")

    def has_add_permission(self, request):
        return False

    @admin.display(description="Document")
    def document(self, d):
        return _document_link(d)


@admin.register(VendorProfile)
class VendorProfileAdmin(admin.ModelAdmin):
    list_display = ("store_name", "user", "vendor_type", "status", "is_verified", "is_exclusive", "can_sell", "country", "created_at")
    list_filter = ("status", "vendor_type", "is_verified", "is_exclusive", "can_sell", "country")
    search_fields = ("store_name", "legal_name", "user__email", "contact_email")
    prepopulated_fields = {"slug": ("store_name",)}
    inlines = [VendorDocumentInline]
    actions = ["approve", "reject", "suspend", "restrict_selling", "restore_selling"]

    @admin.action(description="Approve selected vendors")
    def approve(self, request, qs):
        for v in qs:
            v.approve(request.user)
            audit("vendor.approved", request=request, target=v)
            notify(v.user, "vendor_approved", {"vendor": v}, url="/vendor/")
        messages.success(request, f"Approved {qs.count()} vendor(s).")

    @admin.action(description="Reject selected vendors")
    def reject(self, request, qs):
        qs.update(status=VendorProfile.Status.REJECTED)
        for v in qs:
            audit("vendor.rejected", request=request, target=v)
            notify(v.user, "vendor_rejected", {"vendor": v})

    @admin.action(description="Suspend selected vendors")
    def suspend(self, request, qs):
        qs.update(status=VendorProfile.Status.SUSPENDED, updated_at=timezone.now())
        for v in qs:
            audit("vendor.suspended", request=request, target=v)

    @admin.action(description="Restrict selling privileges")
    def restrict_selling(self, request, qs):
        qs.update(can_sell=False)

    @admin.action(description="Restore selling privileges")
    def restore_selling(self, request, qs):
        qs.update(can_sell=True)


admin.site.register(VendorFollow)
