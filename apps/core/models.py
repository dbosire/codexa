from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import models
from django.utils.translation import gettext_lazy as _


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Currency(TimeStampedModel):
    """Supported currency with a configurable exchange rate against the base currency (USD)."""

    code = models.CharField(max_length=3, unique=True)
    name = models.CharField(max_length=50)
    symbol = models.CharField(max_length=8)
    rate_to_base = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("1"),
        help_text=_("How many units of this currency equal 1 unit of the base currency."),
    )
    decimal_places = models.PositiveSmallIntegerField(default=2)
    auto_update = models.BooleanField(default=True, help_text=_("Refresh the rate automatically from the exchange-rate feed"))
    markup_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), help_text=_("Added on top of the market rate to cover FX costs"))
    rate_updated_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "currencies"
        ordering = ["code"]

    def __str__(self):
        return self.code

    def from_base(self, amount):
        q = Decimal(1).scaleb(-self.decimal_places)
        return (Decimal(amount) * self.rate_to_base).quantize(q, rounding=ROUND_HALF_UP)

    def to_base(self, amount):
        return (Decimal(amount) / self.rate_to_base).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class TaxRule(TimeStampedModel):
    """Tax rate on digital goods for a jurisdiction (e.g. KE VAT 16%, EU VAT per country)."""

    country = models.CharField(max_length=2, help_text=_("ISO 3166-1 alpha-2 code"), db_index=True)
    region = models.CharField(max_length=64, blank=True)
    name = models.CharField(max_length=64)
    rate = models.DecimalField(max_digits=5, decimal_places=2, help_text=_("Percentage, e.g. 16.00"))
    is_inclusive = models.BooleanField(default=False, help_text=_("Prices already include this tax"))
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["country", "region"]

    def __str__(self):
        return f"{self.name} ({self.country}) {self.rate}%"


class MarketplaceSettings(models.Model):
    """Singleton holding marketplace-wide business configuration editable by administrators."""

    site_name = models.CharField(max_length=100, default="Codexa")
    support_email = models.EmailField(default="support@codexa.local")
    default_commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("40.00"),
                                                  help_text=_("Platform share of each sale (%). Vendors receive the rest - 40 means a 60:40 vendor/platform split."))
    exclusive_commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("40.00"),
                                                    help_text=_("Platform share for exclusive vendors (%). Same as the default for a uniform 60:40 split."))

    @property
    def vendor_share(self):
        return Decimal("100") - self.default_commission_rate
    settlement_days = models.PositiveIntegerField(default=14, help_text=_("Days before earnings become withdrawable"))
    min_withdrawal_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("50.00"))
    refund_window_days = models.PositiveIntegerField(default=14)
    download_link_ttl_minutes = models.PositiveIntegerField(default=30)
    default_download_limit = models.PositiveIntegerField(default=0, help_text=_("0 = unlimited downloads"))
    default_support_months = models.PositiveIntegerField(default=6)
    support_extension_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("37.50"),
        help_text=_("Default price to extend support at purchase, as % of the licence price"))
    support_renewal_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("62.50"),
        help_text=_("Default price to renew support after purchase, as % of the licence price"))
    affiliate_commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("10.00"))
    affiliate_cookie_days = models.PositiveIntegerField(default=30)
    require_vendor_verification = models.BooleanField(default=True)
    allow_guest_checkout = models.BooleanField(default=True)
    vendor_coupons_enabled = models.BooleanField(default=True)
    maintenance_mode = models.BooleanField(default=False)
    terms_version = models.CharField(max_length=20, default="2026-01")
    data_retention_days = models.PositiveIntegerField(default=365 * 7, help_text=_("Financial records retention"))

    class Meta:
        verbose_name = verbose_name_plural = "marketplace settings"

    def __str__(self):
        return "Marketplace settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        cache.delete("marketplace_settings")

    @classmethod
    def get(cls):
        obj = cache.get("marketplace_settings")
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
            cache.set("marketplace_settings", obj, 300)
        return obj


class AuditLog(models.Model):
    """Append-only record of important account, product, financial and administrative actions."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    target_repr = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["target_type", "target_id"])]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log entries cannot be deleted.")


class DataRequest(TimeStampedModel):
    """Data-subject request under the Kenya Data Protection Act 2019 / GDPR."""

    class Kind(models.TextChoices):
        ACCESS = "access", _("Access / export my data")
        CORRECTION = "correction", _("Correct my data")
        DELETION = "deletion", _("Delete my data")

    class Status(models.TextChoices):
        OPEN = "open", _("Open")
        IN_PROGRESS = "in_progress", _("In progress")
        COMPLETED = "completed", _("Completed")
        REJECTED = "rejected", _("Rejected")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="data_requests")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    details = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resolution = models.TextField(blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.get_kind_display()} - {self.user}"


class CookieConsent(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE)
    session_key = models.CharField(max_length=64, blank=True)
    analytics = models.BooleanField(default=False)
    marketing = models.BooleanField(default=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
