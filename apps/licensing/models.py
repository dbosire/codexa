import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import random_code


class LicenceType(TimeStampedModel):
    name = models.CharField(max_length=60)
    slug = models.SlugField(unique=True)
    summary = models.CharField(max_length=255)
    permitted_usage = models.TextField(help_text=_("What the buyer may do (one point per line)"))
    prohibited_usage = models.TextField(blank=True)
    price_multiplier = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("1.00"), help_text=_("Default price relative to the regular licence"))
    end_products = models.PositiveIntegerField(default=1, help_text=_("Number of end products allowed (0 = unlimited)"))
    allows_paid_end_product = models.BooleanField(default=False, help_text=_("End users may be charged"))
    max_activations = models.PositiveIntegerField(default=1, help_text=_("Domains/devices; 0 = unlimited"))
    validity_days = models.PositiveIntegerField(null=True, blank=True, help_text=_("Empty = perpetual"))
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.name

    def permitted_list(self):
        return [x.strip() for x in self.permitted_usage.splitlines() if x.strip()]

    def prohibited_list(self):
        return [x.strip() for x in self.prohibited_usage.splitlines() if x.strip()]


class ProductLicenceOption(models.Model):
    """Which licences a vendor offers for a product, with an optional explicit price."""

    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="licence_options_set")
    licence_type = models.ForeignKey(LicenceType, on_delete=models.PROTECT)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, help_text=_("Empty = regular price × multiplier"))
    is_enabled = models.BooleanField(default=True)
    # Hosted API products: what this licence buys
    monthly_quota = models.PositiveIntegerField(null=True, blank=True, help_text=_("API calls per calendar month (empty = unlimited)"))
    rate_limit_per_minute = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        unique_together = ("product", "licence_type")

    def effective_price(self):
        return self.product.price_for(self.licence_type)


def make_licence_key():
    return "CDX-" + "-".join(random_code(5) for _ in range(4))


class Licence(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        SUSPENDED = "suspended", _("Suspended")
        REVOKED = "revoked", _("Revoked")
        EXPIRED = "expired", _("Expired")
        REFUNDED = "refunded", _("Refunded")

    key = models.CharField(max_length=40, unique=True, default=make_licence_key)
    purchase_code = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="licences")
    licence_type = models.ForeignKey(LicenceType, on_delete=models.PROTECT)
    order_item = models.OneToOneField("orders.OrderItem", null=True, blank=True, on_delete=models.PROTECT, related_name="licence")
    subscription = models.ForeignKey("marketing.Subscription", null=True, blank=True, on_delete=models.SET_NULL, related_name="licences")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="licences")
    buyer_email = models.EmailField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    max_activations = models.PositiveIntegerField(default=1, help_text=_("0 = unlimited"))
    expires_at = models.DateTimeField(null=True, blank=True)
    supported_until = models.DateTimeField(null=True, blank=True)
    download_limit = models.PositiveIntegerField(default=0, help_text=_("0 = unlimited"))
    downloads_used = models.PositiveIntegerField(default=0)
    status_reason = models.CharField(max_length=255, blank=True)
    monthly_quota = models.PositiveIntegerField(null=True, blank=True, help_text=_("Hosted APIs: calls per month (empty = unlimited)"))
    rate_limit_per_minute = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.key} - {self.product}"

    @classmethod
    def issue(cls, *, product, licence_type, buyer_email, customer=None, order_item=None, subscription=None, extra_support_months=0):
        from apps.core.models import MarketplaceSettings

        now = timezone.now()
        lic = cls.objects.create(
            product=product,
            licence_type=licence_type,
            order_item=order_item,
            subscription=subscription,
            customer=customer,
            buyer_email=buyer_email,
            max_activations=licence_type.max_activations,
            expires_at=now + timedelta(days=licence_type.validity_days) if licence_type.validity_days else None,
            supported_until=now + timedelta(days=30 * (product.support_months + extra_support_months)) if product.support_months else None,
            download_limit=MarketplaceSettings.get().default_download_limit,
        )
        opt = ProductLicenceOption.objects.filter(product=product, licence_type=licence_type).first()
        if opt and (opt.monthly_quota or opt.rate_limit_per_minute):
            lic.monthly_quota, lic.rate_limit_per_minute = opt.monthly_quota, opt.rate_limit_per_minute
            lic.save(update_fields=["monthly_quota", "rate_limit_per_minute"])
        lic.log(LicenceEvent.Kind.CREATED)
        return lic

    def usage_this_month(self):
        period = timezone.now().strftime("%Y-%m")
        u = self.api_usage.filter(period=period).first()
        return u.calls if u else 0

    @property
    def is_valid(self):
        if self.status != self.Status.ACTIVE:
            return False
        return not (self.expires_at and self.expires_at < timezone.now())

    @property
    def support_active(self):
        return bool(self.supported_until and self.supported_until > timezone.now())

    @property
    def support_days_left(self):
        if not self.support_active:
            return 0
        return (self.supported_until - timezone.now()).days

    @property
    def support_seats(self):
        return max(1, self.order_item.quantity if self.order_item_id else 1)

    @property
    def support_renewal_price(self):
        return self.product.support_renewal_price(self.licence_type) * self.support_seats

    @property
    def support_expiring_soon(self):
        return self.support_active and self.support_days_left <= 30

    @property
    def can_renew_support(self):
        return self.status == self.Status.ACTIVE and self.product.offers_support_extension

    def extend_support(self, months, reason=""):
        """Add `months` of support from today, or from the current end date if support is still running."""
        start = max(self.supported_until or timezone.now(), timezone.now())
        self.supported_until = start + timedelta(days=30 * months)
        self.save(update_fields=["supported_until", "updated_at"])
        self.log(LicenceEvent.Kind.SUPPORT_EXTENDED, data={"months": months, "note": reason, "supported_until": self.supported_until.isoformat()})

    def revoke_support(self, months, reason=""):
        if self.supported_until:
            self.supported_until -= timedelta(days=30 * months)
            self.save(update_fields=["supported_until", "updated_at"])
        self.log(LicenceEvent.Kind.SUPPORT_REDUCED, data={"months": months, "note": reason})

    def active_activations(self):
        return self.activations.filter(is_active=True)

    def can_activate(self):
        return self.max_activations == 0 or self.active_activations().count() < self.max_activations

    def set_status(self, status, reason="", actor=None):
        old = self.status
        self.status = status
        self.status_reason = reason
        self.save(update_fields=["status", "status_reason", "updated_at"])
        self.log(LicenceEvent.Kind.STATUS_CHANGED, actor=actor, data={"from": old, "to": status, "reason": reason})
        if status in (self.Status.REVOKED, self.Status.SUSPENDED, self.Status.REFUNDED) and old != status:
            from apps.api.webhooks import emit, licence_payload

            emit("licence.revoked", self.product.vendor.user, licence_payload(self, previous_status=old, reason=reason))

    def renew(self, days, actor=None):
        base = max(self.expires_at or timezone.now(), timezone.now())
        self.expires_at = base + timedelta(days=days)
        if self.status == self.Status.EXPIRED:
            self.status = self.Status.ACTIVE
        self.save(update_fields=["expires_at", "status", "updated_at"])
        self.log(LicenceEvent.Kind.RENEWED, actor=actor, data={"days": days})

    def log(self, kind, *, actor=None, ip=None, data=None):
        LicenceEvent.objects.create(licence=self, kind=kind, actor=actor, ip_address=ip, data=data or {})


class LicenceActivation(TimeStampedModel):
    licence = models.ForeignKey(Licence, on_delete=models.CASCADE, related_name="activations")
    domain = models.CharField(max_length=255, blank=True, db_index=True)
    instance_id = models.CharField(max_length=128, blank=True, help_text=_("Device / installation identifier"))
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ApiUsage(models.Model):
    """Monthly call counter for hosted-API licences (metered via /api/v1/metering/)."""

    licence = models.ForeignKey(Licence, on_delete=models.CASCADE, related_name="api_usage")
    period = models.CharField(max_length=7, help_text="YYYY-MM")
    calls = models.PositiveBigIntegerField(default=0)
    rejected = models.PositiveBigIntegerField(default=0)
    last_call_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("licence", "period")
        ordering = ["-period"]


class LicenceEvent(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", _("Created")
        ACTIVATED = "activated", _("Activated")
        DEACTIVATED = "deactivated", _("Deactivated")
        VERIFIED = "verified", _("Verified")
        VERIFY_FAILED = "verify_failed", _("Verification failed")
        STATUS_CHANGED = "status_changed", _("Status changed")
        RENEWED = "renewed", _("Renewed")
        DOWNLOADED = "downloaded", _("Downloaded")
        SUPPORT_EXTENDED = "support_extended", _("Support extended")
        SUPPORT_REDUCED = "support_reduced", _("Support reduced")

    licence = models.ForeignKey(Licence, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
