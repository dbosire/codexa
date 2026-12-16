from django.contrib import admin, messages

from apps.core.utils import audit

from .gateways.base import VerifyResult
from .models import Payment, PaymentGatewayConfig, ReconciliationReport, Refund, WebhookEvent
from .services import apply_result, verify_payment


@admin.register(PaymentGatewayConfig)
class PaymentGatewayConfigAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "is_active", "is_sandbox", "supported_currencies", "fee_percent", "order")
    list_editable = ("is_active", "order")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("reference", "order", "gateway", "method_detail", "amount", "currency", "status", "provider_receipt", "created_at")
    list_filter = ("status", "gateway", "currency")
    search_fields = ("reference", "provider_reference", "provider_receipt", "order__number", "phone")
    readonly_fields = [f.name for f in Payment._meta.fields]
    actions = ["requery", "confirm_bank_transfer"]

    @admin.action(description="Re-query provider for status")
    def requery(self, request, qs):
        for p in qs:
            verify_payment(p)

    @admin.action(description="Confirm manual bank transfer received")
    def confirm_bank_transfer(self, request, qs):
        for p in qs.filter(gateway="bank", status__in=["pending", "initiated"]):
            apply_result(p, VerifyResult(status="succeeded", receipt=f"BANK-{p.reference}", amount=p.amount, currency=p.currency))
            audit("payment.bank_confirmed", request=request, target=p)
        messages.success(request, "Bank transfers confirmed; orders fulfilled.")


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ("gateway", "event_type", "event_id", "signature_valid", "processed", "error", "created_at")
    list_filter = ("gateway", "processed", "signature_valid")
    readonly_fields = [f.name for f in WebhookEvent._meta.fields]


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ("reference", "payment", "order_item", "amount_base", "status", "processed_by", "created_at")
    list_filter = ("status",)


@admin.register(ReconciliationReport)
class ReconciliationReportAdmin(admin.ModelAdmin):
    list_display = ("gateway", "date", "internal_count", "internal_total", "provider_count", "provider_total")
    actions = ["run"]

    @admin.action(description="Run reconciliation")
    def run(self, request, qs):
        from .tasks import reconcile_gateway

        for r in qs:
            reconcile_gateway(r.gateway, r.date.isoformat())
