from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import random_code


class Coupon(TimeStampedModel):
    class Scope(models.TextChoices):
        MARKETPLACE = "marketplace", _("Marketplace-wide")
        VENDOR = "vendor", _("All products of a vendor")
        PRODUCT = "product", _("Specific products")
        CATEGORY = "category", _("Specific categories")

    class DiscountType(models.TextChoices):
        PERCENT = "percent", _("Percentage")
        FIXED = "fixed", _("Fixed amount")

    code = models.CharField(max_length=40, unique=True)
    description = models.CharField(max_length=200, blank=True)
    scope = models.CharField(max_length=20, choices=Scope.choices, default=Scope.MARKETPLACE)
    vendor = models.ForeignKey("vendors.VendorProfile", null=True, blank=True, on_delete=models.CASCADE, related_name="coupons")
    products = models.ManyToManyField("catalog.Product", blank=True)
    categories = models.ManyToManyField("catalog.Category", blank=True)
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices, default=DiscountType.PERCENT)
    value = models.DecimalField(max_digits=10, decimal_places=2)
    max_discount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    min_purchase = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    starts_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True, help_text=_("Total redemptions; empty = unlimited"))
    per_user_limit = models.PositiveIntegerField(default=1)
    used_count = models.PositiveIntegerField(default=0)
    first_purchase_only = models.BooleanField(default=False)
    channel = models.CharField(max_length=60, blank=True, help_text=_("Marketing channel tag, e.g. newsletter, instagram"))
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = (self.code or random_code(8)).upper()
        super().save(*args, **kwargs)


class CouponRedemption(models.Model):
    coupon = models.ForeignKey(Coupon, on_delete=models.CASCADE, related_name="redemptions")
    order = models.OneToOneField("orders.Order", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    email = models.EmailField()
    discount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)


class Campaign(TimeStampedModel):
    """Marketplace-wide or vendor sale events with banners; discounts apply automatically."""

    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    banner = models.ImageField(upload_to="campaigns/", blank=True)
    vendor = models.ForeignKey("vendors.VendorProfile", null=True, blank=True, on_delete=models.CASCADE, help_text=_("Empty = marketplace-wide"))
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    products = models.ManyToManyField("catalog.Product", blank=True)
    categories = models.ManyToManyField("catalog.Category", blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.name

    @property
    def is_live(self):
        now = timezone.now()
        return self.is_active and self.starts_at <= now <= self.ends_at


class Affiliate(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        SUSPENDED = "suspended", _("Suspended")

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="affiliate")
    code = models.CharField(max_length=20, unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.APPROVED)
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text=_("Empty = marketplace default"))
    website = models.URLField(blank=True)
    promotion_method = models.TextField(blank=True)

    def __str__(self):
        return f"{self.user} ({self.code})"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = random_code(8).lower()
        super().save(*args, **kwargs)


class AffiliateClick(models.Model):
    affiliate = models.ForeignKey(Affiliate, on_delete=models.CASCADE, related_name="clicks")
    ip_hash = models.CharField(max_length=64)
    landing_path = models.CharField(max_length=500)
    referrer = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class AffiliateCommission(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending approval")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")
        PAID = "paid", _("Paid")

    affiliate = models.ForeignKey(Affiliate, on_delete=models.CASCADE, related_name="commissions")
    order = models.OneToOneField("orders.Order", on_delete=models.CASCADE, related_name="affiliate_commission")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    fraud_flags = models.JSONField(default=list, blank=True)


class SubscriptionPlan(TimeStampedModel):
    class Interval(models.TextChoices):
        MONTH = "month", _("Monthly")
        YEAR = "year", _("Annual")

    class Audience(models.TextChoices):
        CUSTOMER = "customer", _("Customer membership")
        VENDOR = "vendor", _("Vendor plan")

    name = models.CharField(max_length=80)
    slug = models.SlugField(unique=True)
    audience = models.CharField(max_length=20, choices=Audience.choices, default=Audience.CUSTOMER)
    description = models.TextField(blank=True)
    features = models.TextField(blank=True, help_text=_("One per line"))
    interval = models.CharField(max_length=10, choices=Interval.choices, default=Interval.MONTH)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    is_free = models.BooleanField(default=False)
    download_quota = models.PositiveIntegerField(default=0, help_text=_("Per period; 0 = unlimited"))
    member_discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), help_text=_("Discount on regular purchases"))
    categories = models.ManyToManyField("catalog.Category", blank=True, help_text=_("Categories with subscription-eligible items"))
    vendor_commission_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text=_("Vendor plans: commission override"))
    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "price"]

    def __str__(self):
        return f"{self.name} ({self.get_interval_display()})"

    def feature_list(self):
        return [f.strip() for f in self.features.splitlines() if f.strip()]


class Subscription(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending payment")
        ACTIVE = "active", _("Active")
        PAST_DUE = "past_due", _("Past due")
        CANCELLED = "cancelled", _("Cancelled")
        EXPIRED = "expired", _("Expired")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscriptions")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    auto_renew = models.BooleanField(default=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    downloads_this_period = models.PositiveIntegerField(default=0)
    expiry_notified = models.BooleanField(default=False)
    # Auto-renewal
    renewal_gateway = models.CharField(max_length=20, blank=True, help_text=_("Gateway used for the last successful payment"))
    mpesa_phone = models.CharField(max_length=20, blank=True)
    stripe_customer = models.CharField(max_length=60, blank=True)
    stripe_payment_method = models.CharField(max_length=60, blank=True)
    card_summary = models.CharField(max_length=40, blank=True, help_text=_("e.g. Visa •••• 4242"))
    renewal_attempts = models.PositiveSmallIntegerField(default=0)
    last_renewal_attempt_at = models.DateTimeField(null=True, blank=True)
    grace_until = models.DateTimeField(null=True, blank=True)

    GRACE_DAYS = 3
    MAX_ATTEMPTS = 3

    @property
    def can_auto_charge(self):
        return (self.renewal_gateway == "stripe" and self.stripe_payment_method) or (self.renewal_gateway == "mpesa" and self.mpesa_phone) or self.renewal_gateway == "sandbox"

    def __str__(self):
        return f"{self.user} - {self.plan}"

    @property
    def is_active(self):
        now = timezone.now()
        if self.status == self.Status.ACTIVE and self.current_period_end and self.current_period_end > now:
            return True
        # Keep access during the grace period while a renewal is retried.
        return self.status == self.Status.PAST_DUE and self.grace_until and self.grace_until > now
