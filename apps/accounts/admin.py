from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.core.utils import audit

from .models import NotificationPreference, PhoneVerification, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("email", "display_name", "account_status", "is_vendor_display", "is_staff", "date_joined", "last_login")
    list_filter = ("account_status", "is_staff", "is_superuser", "groups", "country")
    search_fields = ("email", "username", "display_name", "phone")
    ordering = ("-date_joined",)
    actions = ["suspend", "activate", "deactivate", "force_logout"]
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Codexa profile", {"fields": ("display_name", "phone", "phone_verified", "avatar", "bio", "website", "social_links", "country", "city", "preferred_currency")}),
        ("Status", {"fields": ("account_status", "status_reason", "session_epoch", "terms_accepted_version", "marketing_consent", "deactivated_at")}),
    )

    @admin.display(boolean=True, description="Vendor")
    def is_vendor_display(self, obj):
        return obj.is_vendor

    def _set_status(self, request, qs, status):
        for u in qs:
            u.account_status = status
            u.save(update_fields=["account_status"])
            u.force_logout()
            audit(f"account.{status}", request=request, target=u)
        messages.success(request, f"{qs.count()} account(s) set to {status}.")

    @admin.action(description="Suspend selected accounts")
    def suspend(self, request, qs):
        self._set_status(request, qs, User.Status.SUSPENDED)

    @admin.action(description="Activate selected accounts")
    def activate(self, request, qs):
        self._set_status(request, qs, User.Status.ACTIVE)

    @admin.action(description="Deactivate selected accounts")
    def deactivate(self, request, qs):
        self._set_status(request, qs, User.Status.DEACTIVATED)

    @admin.action(description="Force logout on all devices")
    def force_logout(self, request, qs):
        for u in qs:
            u.force_logout()
            audit("account.forced_logout", request=request, target=u)


admin.site.register(NotificationPreference)


@admin.register(PhoneVerification)
class PhoneVerificationAdmin(admin.ModelAdmin):
    list_display = ("user", "phone", "attempts", "expires_at", "verified_at")
    readonly_fields = ("code_hash",)
