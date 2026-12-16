from django.contrib import admin

from .models import SandboxConfig, SandboxSession


@admin.register(SandboxConfig)
class SandboxConfigAdmin(admin.ModelAdmin):
    list_display = ("product", "provider", "is_enabled", "ttl_minutes", "max_concurrent", "launches")
    exclude = ("shared_password",)


@admin.register(SandboxSession)
class SandboxSessionAdmin(admin.ModelAdmin):
    list_display = ("config", "user", "status", "expires_at", "created_at", "error")
    list_filter = ("status",)
    exclude = ("password",)
