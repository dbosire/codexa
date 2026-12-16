from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import make_reference


class PaymentGatewayConfig(TimeStampedModel):
    """Admin-managed gateway switchboard. Secrets live in environment variables, never here."""

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    is_sandbox = models.BooleanField(default=True)
    supported_currencies = models.CharField(max_length=100, default="USD", help_text=_("Comma separated; first is preferred"))
    fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), help_text=_("Estimated gateway fee for ledger"))
    fee_fixed = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    order = models.PositiveIntegerField(default=0)
    options = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.name

    def currencies(self):
        return [c.strip().upper() for c in self.supported_currencies.split(",") if c.strip()]


class Payment(TimeStampedModel):
    class Status(models.TextChoices):
        INITIATED = "initiated", _("Initiated")
        PENDING = "pending", _("Pending confirmation")
        SUCCEEDED = "succeeded", _("Succeeded")
        FAILED = "failed", _("Failed")
        CANCELLED = "cancelled", _("Cancelled")
        EXPIRED = "expired", _("Expired")
        REFUNDED = "refunded", _("Refunded")
        PARTIALLY_REFUNDED = "partially_refunded", _("Partially refunded")
        REVERSED = "reversed", _("Reversed / chargeback")

    reference = models.CharField(max_length=40, unique=True, editable=False)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    subscription = models.ForeignKey("marketing.Subscription", null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    gateway = models.CharField(max_length=20, db_index=True)
    method_detail = models.CharField(max_length=40, blank=True, help_text=_("e.g. stk_push, paybill, till, card"))
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3)
    amount_base = models.DecimalField(max_digits=12, decimal_places=2, help_text=_("Amount in base currency"))
    fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INITIATED, db_index=True)
    provider_reference = models.CharField(max_length=120, blank=True, db_index=True, help_text=_("CheckoutRequestID / session id / PayPal order id"))
    provider_receipt = models.CharField(max_length=120, blank=True, db_index=True, help_text=_("M-Pesa receipt / charge id / capture id"))
    phone = models.CharField(max_length=20, blank=True)
    redirect_url = models.URLField(max_length=1000, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    attempts = models.PositiveSmallIntegerField(default=1)
    raw = models.JSONField(default=dict, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    refunded_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["gateway", "provider_receipt"], condition=~models.Q(provider_receipt=""), name="uniq_provider_receipt"),
        ]

    def __str__(self):
        return f"{self.reference} {self.gateway} {self.amount} {self.currency} [{self.status}]"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = make_reference("PAY")
        super().save(*args, **kwargs)


class WebhookEvent(models.Model):
    """Every inbound callback is stored first (idempotency + audit + replay)."""

    gateway = models.CharField(max_length=20, db_index=True)
    event_id = models.CharField(max_length=200)
    event_type = models.CharField(max_length=100, blank=True)
    payload = models.JSONField(default=dict)
    headers = models.JSONField(default=dict, blank=True)
    signature_valid = models.BooleanField(default=False)
    processed = models.BooleanField(default=False)
    processed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)
    remote_ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        unique_together = ("gateway", "event_id")
        ordering = ["-created_at"]


class Refund(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        PROCESSED = "processed", _("Processed")
        FAILED = "failed", _("Failed")

    reference = models.CharField(max_length=40, unique=True, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    order_item = models.ForeignKey("orders.OrderItem", null=True, blank=True, on_delete=models.PROTECT, related_name="refunds")
    dispute = models.ForeignKey("support.Dispute", null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds")
    amount_base = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    provider_reference = models.CharField(max_length=120, blank=True)
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    error = models.TextField(blank=True)

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = make_reference("RFD")
        super().save(*args, **kwargs)


class ReconciliationReport(TimeStampedModel):
    gateway = models.CharField(max_length=20)
    date = models.DateField()
    internal_count = models.PositiveIntegerField(default=0)
    internal_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    provider_count = models.PositiveIntegerField(default=0)
    provider_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    mismatches = models.JSONField(default=list, blank=True)
    uploaded_statement = models.FileField(upload_to="reconciliation/", blank=True)

    class Meta:
        unique_together = ("gateway", "date")
