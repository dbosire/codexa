from django.contrib import admin

from .models import APIKey, APIRequestLog, WebhookDelivery, WebhookEndpoint


@admin.register(APIKey)
class APIKeyAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "prefix", "scopes", "last_used_at", "revoked")
    list_filter = ("revoked",)
    readonly_fields = ("key_hash", "prefix")


@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(admin.ModelAdmin):
    list_display = ("url", "user", "is_active", "failures", "disabled_reason")
    list_filter = ("is_active",)
    exclude = ("secret",)


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ("event", "endpoint", "delivered", "status_code", "attempts", "next_attempt_at", "created_at")
    list_filter = ("delivered", "event")
    actions = ["redeliver"]

    @admin.action(description="Redeliver now")
    def redeliver(self, request, qs):
        from .webhooks import deliver

        for d in qs:
            d.delivered = False
            deliver(d)


admin.site.register(APIRequestLog)
