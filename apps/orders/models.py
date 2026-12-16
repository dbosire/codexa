from decimal import Decimal

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import make_reference


class Cart(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="carts")
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    coupon = models.ForeignKey("marketing.Coupon", null=True, blank=True, on_delete=models.SET_NULL)
    email = models.EmailField(blank=True, help_text=_("Captured at checkout for abandoned-cart reminders"))
    is_active = models.BooleanField(default=True)
    abandoned_notified_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Cart {self.pk}"


class CartItem(TimeStampedModel):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE)
    licence_type = models.ForeignKey("licensing.LicenceType", on_delete=models.PROTECT)
    quantity = models.PositiveSmallIntegerField(default=1, help_text=_("Number of licences (seats)"))
    bundle = models.ForeignKey("catalog.Bundle", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    price_override = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, help_text=_("Allocated bundle price"))
    support_months = models.PositiveSmallIntegerField(default=0, help_text=_("Extra support months bought with this line"))
    renews_licence = models.ForeignKey("licensing.Licence", null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                                       help_text=_("Set for a support renewal of an existing licence"))

    class Meta:
        unique_together = ("cart", "product", "licence_type")

    @property
    def is_support_renewal(self):
        return self.renews_licence_id is not None

    @property
    def support_offer_price(self):
        """Per-seat price to extend support for this line (shown even when not selected)."""
        return self.product.support_extension_price(self.licence_type)

    @property
    def support_total_months(self):
        return self.product.support_months + self.product.support_extension_months

    @property
    def support_unit_price(self):
        if self.is_support_renewal:
            return self.product.support_renewal_price(self.licence_type)
        if self.support_months:
            return self.product.support_extension_price(self.licence_type)
        return Decimal("0")

    @property
    def in_live_bundle(self):
        return bool(self.bundle_id and self.price_override is not None and self.bundle and self.bundle.is_live)

    @property
    def unit_price(self):
        if self.is_support_renewal:
            return Decimal("0")
        if self.in_live_bundle:
            return self.price_override
        return self.product.price_for(self.licence_type)

    @property
    def line_total(self):
        return (self.unit_price + self.support_unit_price) * self.quantity


class Order(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Awaiting payment")
        PAID = "paid", _("Paid")
        FAILED = "failed", _("Payment failed")
        CANCELLED = "cancelled", _("Cancelled")
        REFUNDED = "refunded", _("Refunded")
        PARTIALLY_REFUNDED = "partially_refunded", _("Partially refunded")
        DISPUTED = "disputed", _("Disputed / chargeback")

    number = models.CharField(max_length=32, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    billing_name = models.CharField(max_length=150, blank=True)
    billing_company = models.CharField(max_length=150, blank=True)
    billing_tax_id = models.CharField(max_length=64, blank=True)
    country = models.CharField(max_length=2, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)

    # Amounts in BASE currency (USD) - source of truth for ledgers/commissions.
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    discount_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    tax_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    tax_name = models.CharField(max_length=64, blank=True)
    # What the customer pays in their chosen currency.
    currency = models.CharField(max_length=3, default="USD")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("1"))
    total_charged = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))

    coupon = models.ForeignKey("marketing.Coupon", null=True, blank=True, on_delete=models.SET_NULL)
    affiliate = models.ForeignKey("marketing.Affiliate", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    terms_version = models.CharField(max_length=20, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    invoice_number = models.CharField(max_length=32, blank=True)
    fraud_score = models.PositiveSmallIntegerField(default=0)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = make_reference("CDX")
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("orders:detail", args=[self.number])

    @property
    def is_paid(self):
        return self.status in (self.Status.PAID, self.Status.PARTIALLY_REFUNDED)

    def vendors(self):
        return {i.vendor for i in self.items.select_related("vendor")}


class OrderItem(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        PAID = "paid", _("Paid")
        REFUNDED = "refunded", _("Refunded")
        PARTIALLY_REFUNDED = "partially_refunded", _("Partially refunded")
        DISPUTED = "disputed", _("Disputed")

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="order_items")
    vendor = models.ForeignKey("vendors.VendorProfile", on_delete=models.PROTECT, related_name="order_items")
    licence_type = models.ForeignKey("licensing.LicenceType", on_delete=models.PROTECT)
    bundle = models.ForeignKey("catalog.Bundle", null=True, blank=True, on_delete=models.SET_NULL, related_name="order_items")
    product_title = models.CharField(max_length=150)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveSmallIntegerField(default=1)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    tax = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    net_amount = models.DecimalField(max_digits=10, decimal_places=2, help_text=_("Price after discount, excluding tax"))
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    commission_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    vendor_earning = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    refunded_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    support_months = models.PositiveSmallIntegerField(default=0, help_text=_("Support months bought on top of what the item includes"))
    support_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"), help_text=_("Part of the line price paid for support (before discount)"))
    renews_licence = models.ForeignKey("licensing.Licence", null=True, blank=True, on_delete=models.PROTECT, related_name="support_renewals")

    def __str__(self):
        return f"{self.product_title} × {self.quantity}"

    @property
    def is_support_renewal(self):
        return self.renews_licence_id is not None

    @property
    def support_label(self):
        if self.is_support_renewal:
            return f"Support renewal · {self.support_months} months"
        if self.support_months:
            return f"+ {self.support_months} months extended support"
        return ""
