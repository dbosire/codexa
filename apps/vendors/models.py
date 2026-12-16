from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Avg, Count, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


HEX_COLOR = RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use a hex colour like #4F46E5.")
DEFAULT_SECTIONS = ["featured", "bundles", "items", "reviews", "about"]


def protected_storage():
    from django.core.files.storage import storages

    return storages["protected"]


class VendorProfile(TimeStampedModel):
    class Type(models.TextChoices):
        INDIVIDUAL = "individual", _("Individual")
        COMPANY = "company", _("Company")

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending review")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")
        SUSPENDED = "suspended", _("Suspended")

    class PayoutMethod(models.TextChoices):
        MPESA = "mpesa", _("M-Pesa")
        BANK = "bank", _("Bank transfer")
        PAYPAL = "paypal", _("PayPal")
        STRIPE = "stripe", _("Stripe Connect")
        PAYONEER = "payoneer", _("Payoneer")
        WISE = "wise", _("Wise")
        AIRTEL = "airtel_money", _("Airtel Money")

    class PayoutSchedule(models.TextChoices):
        MANUAL = "manual", _("Manual - I request each withdrawal")
        WEEKLY = "weekly", _("Automatic every Monday")
        MONTHLY = "monthly", _("Automatic on the 1st of each month")

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vendor_profile")
    vendor_type = models.CharField(max_length=20, choices=Type.choices, default=Type.INDIVIDUAL)
    store_name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    legal_name = models.CharField(max_length=150, help_text=_("Full legal name or registered company name"))
    registration_number = models.CharField(max_length=64, blank=True)
    tax_id = models.CharField(max_length=64, blank=True, help_text=_("e.g. KRA PIN, VAT number"))
    tagline = models.CharField(max_length=140, blank=True)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to="vendors/logos/", blank=True)
    cover_image = models.ImageField(upload_to="vendors/covers/", blank=True)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=20, blank=True)
    website = models.URLField(blank=True)
    social_links = models.JSONField(default=dict, blank=True)
    country = models.CharField(max_length=2)
    city = models.CharField(max_length=80, blank=True)
    address = models.CharField(max_length=255, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    can_sell = models.BooleanField(default=True, help_text=_("Untick to restrict selling privileges without suspending"))
    is_verified = models.BooleanField(default=False, help_text=_("Identity/business documents verified"))
    is_exclusive = models.BooleanField(default=False, help_text=_("Sells exclusively on Codexa (Exclusive author badge)"))
    is_featured = models.BooleanField(default=False)
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text=_("Overrides category/global rate"))
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    rejection_reason = models.TextField(blank=True)
    agreement_accepted_at = models.DateTimeField(null=True, blank=True)

    # --- Storefront customisation ---
    brand_color = models.CharField(max_length=7, default="#4F46E5", validators=[HEX_COLOR], help_text=_("Primary colour, e.g. #4F46E5"))
    accent_color = models.CharField(max_length=7, default="#06B6D4", validators=[HEX_COLOR])
    layout = models.CharField(max_length=20, choices=[("grid", "Grid"), ("showcase", "Showcase (large cards)"), ("list", "Compact list")], default="grid")
    hero_heading = models.CharField(max_length=120, blank=True, help_text=_("Headline shown on your store banner"))
    hero_subheading = models.CharField(max_length=240, blank=True)
    announcement = models.CharField(max_length=200, blank=True, help_text=_("Short notice bar, e.g. a sale or new release"))
    featured_products = models.ManyToManyField("catalog.Product", blank=True, related_name="+", help_text=_("Up to 6 items pinned to the top"))
    section_order = models.JSONField(default=list, blank=True, help_text=_('Order of sections, e.g. ["featured","bundles","items","reviews","about"]'))
    translations = models.JSONField(default=dict, blank=True, help_text=_('{"sw": {"tagline": "...", "description": "...", "hero_heading": "..."}}'))

    payout_method = models.CharField(max_length=20, choices=PayoutMethod.choices, default=PayoutMethod.MPESA)
    payout_details = models.JSONField(default=dict, blank=True, help_text=_("Masked payout destination details"))
    mpesa_phone = models.CharField(max_length=20, blank=True)
    payout_currency = models.CharField(max_length=3, default="USD")
    payout_schedule = models.CharField(max_length=10, choices=PayoutSchedule.choices, default=PayoutSchedule.MANUAL)
    auto_payout_minimum = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                              help_text=_("Automatic payouts only when the available balance is at least this (USD)"))

    def payout_method_obj(self):
        from apps.finance.models import PayoutMethod

        return PayoutMethod.objects.filter(code=self.payout_method).first()

    def payout_destination(self):
        """Saved details for the chosen method (M-Pesa phone kept in its own column for B2C)."""
        d = dict(self.payout_details or {})
        if self.mpesa_phone:
            d["mpesa_phone"] = self.mpesa_phone
        return d

    def payout_problem(self):
        """Human-readable reason payouts can't be sent right now, or '' if all good."""
        from apps.finance.models import PAYOUT_FIELDS, REQUIRED_PAYOUT_FIELDS

        m = self.payout_method_obj()
        if not m or not m.is_enabled:
            return f"{self.get_payout_method_display()} payouts are no longer offered. Choose another payout method."
        dest = self.payout_destination()
        required = REQUIRED_PAYOUT_FIELDS.get(m.code) or {f[0] for f in PAYOUT_FIELDS.get(m.code, [])}
        missing = [label for key, label, *_ in PAYOUT_FIELDS.get(m.code, []) if key in required and not dest.get(key)]
        if missing:
            return f"Add your {', '.join(missing).lower()} to receive {m.name} payouts."
        if self.payout_currency not in m.currency_list():
            return f"{m.name} pays out in {', '.join(m.currency_list())}. Update your payout currency."
        return ""

    class Meta:
        ordering = ["store_name"]

    def __str__(self):
        return self.store_name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.store_name)[:80] or "store"
            slug, n = base, 1
            while VendorProfile.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                n += 1
                slug = f"{base}-{n}"
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("vendors:storefront", args=[self.slug])

    @property
    def is_active_seller(self):
        return self.status == self.Status.APPROVED and self.can_sell and self.user.account_status == "active"

    def approve(self, by):
        self.status = self.Status.APPROVED
        self.approved_at = timezone.now()
        self.approved_by = by
        self.rejection_reason = ""
        self.save()

    def sections(self):
        order = [s for s in (self.section_order or []) if s in DEFAULT_SECTIONS]
        return order + [s for s in DEFAULT_SECTIONS if s not in order]

    def localized(self, language, field):
        lang = (language or "en")[:2]
        value = ((self.translations or {}).get(lang) or {}).get(field)
        return value or getattr(self, field)

    def stats(self):
        from apps.catalog.models import Product

        products = Product.objects.filter(vendor=self, status=Product.Status.PUBLISHED)
        agg = products.aggregate(sales=Sum("sales_count"), rating=Avg("rating_avg"), reviews=Sum("rating_count"), n=Count("id"))
        return {
            "products": agg["n"] or 0,
            "sales": agg["sales"] or 0,
            "rating": round(agg["rating"] or 0, 2),
            "reviews": agg["reviews"] or 0,
            "followers": self.followers.count(),
        }


class VendorDocument(TimeStampedModel):
    class Kind(models.TextChoices):
        NATIONAL_ID = "national_id", _("National ID")
        PASSPORT = "passport", _("Passport")
        BUSINESS_REG = "business_registration", _("Business registration certificate")
        TAX_CERT = "tax_certificate", _("Tax registration (e.g. KRA PIN)")
        PROOF_OF_ADDRESS = "proof_of_address", _("Proof of address")
        OTHER = "other", _("Other")

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        ACCEPTED = "accepted", _("Accepted")
        REJECTED = "rejected", _("Rejected")

    vendor = models.ForeignKey(VendorProfile, on_delete=models.CASCADE, related_name="documents")
    kind = models.CharField(max_length=40, choices=Kind.choices)
    file = models.FileField(upload_to="kyc/%Y/%m/", storage=protected_storage)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.vendor} - {self.get_kind_display()}"


class VendorReputation(models.Model):
    """Composite 0–100 author score, recomputed daily (see apps.vendors.reputation)."""

    vendor = models.OneToOneField(VendorProfile, on_delete=models.CASCADE, related_name="reputation")
    score = models.PositiveSmallIntegerField(default=0)
    level = models.CharField(max_length=30, default="New Author")
    components = models.JSONField(default=dict, help_text=_("{rating, support, satisfaction, sales, maintenance, trust} each 0–100"))
    stats = models.JSONField(default=dict, help_text=_("Raw inputs: avg rating, reviews, median response hours, refund rate …"))
    computed_at = models.DateTimeField(auto_now=True)

    LEVEL_STYLE = {"Elite Author": "elite", "Trusted Author": "trusted", "Established Author": "established", "Rising Author": "rising", "New Author": "new"}

    def __str__(self):
        return f"{self.vendor} {self.score} ({self.level})"

    @property
    def style(self):
        return self.LEVEL_STYLE.get(self.level, "new")


class VendorFollow(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="following_vendors")
    vendor = models.ForeignKey(VendorProfile, on_delete=models.CASCADE, related_name="followers")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "vendor")
