from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import sanitize_html
from apps.vendors.models import VendorProfile, protected_storage


def unique_slug(model, value, pk=None, max_length=200):
    base = slugify(value)[: max_length - 6] or "item"
    slug, n = base, 1
    while model.objects.filter(slug=slug).exclude(pk=pk).exists():
        n += 1
        slug = f"{base}-{n}"
    return slug


class ItemType(models.TextChoices):
    """What a buyer is getting - orthogonal to category (a 'School Management' system can be Laravel or Django)."""

    SYSTEM = "system", _("Complete system")
    APP = "app", _("App")
    PLUGIN = "plugin", _("Plugin / extension")
    THEME = "theme", _("Theme / template")
    DESIGN = "design", _("UI kit / design")
    ASSET = "asset", _("Graphics, audio, video & 3D")
    API = "api", _("API / SDK")
    AI = "ai", _("AI tool")
    DOC = "doc", _("eBook / course")


ITEM_TYPE_INFO = {
    # slug-friendly key: (title, tagline, icon)
    "system": ("Complete systems", "Ready-to-run business software - school, hospital, POS, ERP, SACCO and more, with admin panels and source code.", "cube"),
    "app": ("Apps", "Web, mobile and desktop applications you can rebrand and launch.", "mobile"),
    "plugin": ("Plugins & extensions", "Add features to WordPress, WooCommerce, Shopify, Laravel, Django, browsers and more.", "plug"),
    "theme": ("Themes & templates", "Website themes, HTML templates, admin dashboards and landing pages.", "layout"),
    "design": ("UI kits & design", "Figma, Adobe XD and Sketch kits, design systems and icons.", "figma"),
    "asset": ("Creative assets", "Graphics, audio, video and 3D assets.", "image"),
    "api": ("APIs & SDKs", "Hosted APIs, SDKs and developer tools.", "code"),
    "ai": ("AI tools", "AI agents, prompt packs, models and automations.", "ai"),
    "doc": ("eBooks & courses", "Technical guides, manuals and courses.", "book"),
}


class Industry(models.Model):
    """Vertical a system or app serves - education, healthcare, retail… Used for 'shop by industry'."""

    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=70, unique=True)
    icon = models.CharField(max_length=8, blank=True, help_text=_("Emoji or short glyph"))
    description = models.CharField(max_length=255, blank=True)
    is_featured = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name_plural = "industries"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("catalog:industry", args=[self.slug])


class Category(TimeStampedModel):
    """Unlimited nesting via self-referencing parent."""

    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    icon = models.CharField(max_length=40, blank=True, help_text=_("Icon keyword, e.g. code, wordpress, mobile"))
    image = models.ImageField(upload_to="categories/", blank=True)
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)
    # Category-specific submission requirements
    submission_guidelines = models.TextField(blank=True)
    allowed_extensions = models.CharField(max_length=255, blank=True, help_text=_("Comma separated; empty = platform default"))
    requires_live_demo = models.BooleanField(default=False)
    requires_documentation = models.BooleanField(default=False)
    min_screenshots = models.PositiveSmallIntegerField(default=1)
    review_team = models.ForeignKey(Group, null=True, blank=True, on_delete=models.SET_NULL, help_text=_("Reviewer group for this category"))
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    seo_title = models.CharField(max_length=160, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    default_item_type = models.CharField(max_length=20, choices=ItemType.choices, blank=True, help_text=_("New items in this category default to this type"))

    def effective_item_type(self):
        for c in reversed(self.ancestors(include_self=True)):
            if c.default_item_type:
                return c.default_item_type
        return ""

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["order", "name"]

    def __str__(self):
        return " › ".join(c.name for c in self.ancestors(include_self=True))

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Category, self.name, self.pk)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("catalog:category", args=[self.slug])

    def ancestors(self, include_self=False):
        chain, node = [], (self if include_self else self.parent)
        while node is not None:
            chain.insert(0, node)
            node = node.parent
        return chain

    def descendant_ids(self, include_self=True):
        ids, frontier = ([self.pk] if include_self else []), [self.pk]
        while frontier:
            children = list(Category.objects.filter(parent_id__in=frontier).values_list("pk", flat=True))
            ids.extend(children)
            frontier = children
        return ids

    def allowed_extension_list(self):
        if self.allowed_extensions:
            return [e.strip().lower().lstrip(".") for e in self.allowed_extensions.split(",") if e.strip()]
        for anc in reversed(self.ancestors()):
            if anc.allowed_extensions:
                return anc.allowed_extension_list()
        return settings.ALLOWED_PRODUCT_EXTENSIONS


class CategoryAttribute(models.Model):
    """Custom attribute (e.g. Framework, PHP version, Figma auto-layout) captured per category."""

    class FieldType(models.TextChoices):
        TEXT = "text", _("Text")
        NUMBER = "number", _("Number")
        SELECT = "select", _("Single choice")
        MULTI = "multiselect", _("Multiple choice")
        BOOL = "bool", _("Yes / No")

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="attributes")
    name = models.CharField(max_length=80)
    key = models.SlugField(max_length=80)
    field_type = models.CharField(max_length=20, choices=FieldType.choices, default=FieldType.TEXT)
    options = models.TextField(blank=True, help_text=_("One option per line for choice fields"))
    is_required = models.BooleanField(default=False)
    is_filterable = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        unique_together = ("category", "key")

    def __str__(self):
        return f"{self.category.name}: {self.name}"

    def option_list(self):
        return [o.strip() for o in self.options.splitlines() if o.strip()]


class Tag(models.Model):
    name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Tag, self.name, self.pk, 60)
        super().save(*args, **kwargs)


class ProductQuerySet(models.QuerySet):
    def published(self):
        return self.filter(status=Product.Status.PUBLISHED, vendor__status="approved", vendor__can_sell=True)

    def purchasable(self):
        return self.published().filter(sales_enabled=True)


class Product(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        PENDING = "pending", _("Pending review")
        CHANGES_REQUESTED = "changes_requested", _("Changes requested")
        APPROVED = "approved", _("Approved (unpublished)")
        REJECTED = "rejected", _("Rejected")
        PUBLISHED = "published", _("Published")
        SUSPENDED = "suspended", _("Suspended")
        ARCHIVED = "archived", _("Archived")

    class Kind(models.TextChoices):
        DOWNLOAD = "download", _("Downloadable item")
        API = "api", _("Hosted API / SaaS access")

    class Deployment(models.TextChoices):
        SELF_HOSTED = "self_hosted", _("Self-hosted (you install it)")
        SAAS = "saas", _("Hosted for you (SaaS)")
        BOTH = "both", _("Self-hosted or hosted")

    vendor = models.ForeignKey(VendorProfile, on_delete=models.PROTECT, related_name="products")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.DOWNLOAD, db_index=True)
    item_type = models.CharField(max_length=20, choices=ItemType.choices, blank=True, db_index=True, help_text=_("Defaults from the category"))
    industries = models.ManyToManyField(Industry, blank=True, related_name="products")
    # --- Complete systems & apps ---
    deployment = models.CharField(max_length=20, choices=Deployment.choices, blank=True)
    modules = models.TextField(blank=True, help_text=_("One module per line, e.g. 'Student admissions - enrol, transfer, alumni'"))
    user_roles = models.TextField(blank=True, help_text=_("One role per line, e.g. 'Admin', 'Teacher', 'Parent'"))
    includes_admin_panel = models.BooleanField(default=False)
    includes_mobile_app = models.BooleanField(default=False)
    includes_source_code = models.BooleanField(default=True)
    white_label = models.BooleanField(default=False, help_text=_("Buyers may rebrand it under their own name"))
    multi_tenant = models.BooleanField(default=False, help_text=_("One install can serve many organisations"))
    demo_logins = models.TextField(blank=True, help_text=_("Public demo accounts, one per line: 'Admin - admin@demo.test / demo123'"))
    installation_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, help_text=_("Optional installation & setup service offered by the author (USD)"))
    customization_available = models.BooleanField(default=False, help_text=_("Author accepts paid customisation requests"))
    # Plugins
    host_platform = models.CharField(max_length=60, blank=True, help_text=_("What the plugin extends, e.g. WordPress, WooCommerce, Shopify, Laravel, Chrome"))
    api_base_url = models.URLField(blank=True, help_text=_("Hosted APIs: base URL buyers call"))
    openapi_url = models.URLField(blank=True, help_text=_("Hosted APIs: OpenAPI / Swagger spec URL"))
    title = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, unique=True)
    short_description = models.CharField(max_length=280)
    description = models.TextField(help_text=_("Rich text (sanitised)"))
    primary_category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="primary_products")
    categories = models.ManyToManyField(Category, blank=True, related_name="products")
    tags = models.ManyToManyField(Tag, blank=True, related_name="products")
    keywords = models.CharField(max_length=255, blank=True, help_text=_("Extra searchable keywords"))

    thumbnail = models.ImageField(upload_to="products/thumbs/%Y/%m/", blank=True, verbose_name=_("Card image"),
                                  help_text=_("Shown on item cards. 3:2 ratio, at least 600×400 (1200×800 recommended). JPG, PNG or WebP up to 5 MB."))
    cover_is_generated = models.BooleanField(default=False, editable=False, help_text=_("Card image is Codexa default artwork (re-rendered when the title or category changes)"))
    preview_image = models.ImageField(upload_to="products/previews/%Y/%m/", blank=True)
    video_url = models.URLField(blank=True, help_text=_("YouTube/Vimeo promo video"))
    demo_url = models.URLField(blank=True, help_text=_("Live demo / hosted preview"))
    documentation_url = models.URLField(blank=True)

    is_free = models.BooleanField(default=False)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)], help_text=_("Regular licence price in the vendor's currency"))
    sale_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    sale_ends_at = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="USD")

    features = models.TextField(blank=True, help_text=_("One feature per line"))
    requirements = models.TextField(blank=True, help_text=_("Server/software requirements, one per line"))
    compatible_with = models.CharField(max_length=255, blank=True, help_text=_("Comma separated, e.g. Chrome, Safari, PHP 8.3"))
    languages = models.CharField(max_length=255, blank=True, help_text=_("Programming languages, comma separated"))
    frameworks = models.CharField(max_length=255, blank=True, help_text=_("Frameworks, comma separated"))
    platforms = models.CharField(max_length=255, blank=True, help_text=_("e.g. Android, iOS, Web, Windows"))
    dependencies = models.TextField(blank=True)
    attributes = models.JSONField(default=dict, blank=True, help_text=_("Values for category attributes"))
    installation_instructions = models.TextField(blank=True)
    support_months = models.PositiveSmallIntegerField(default=6, help_text=_("Support included with every licence (0 = no support)"))
    support_extension_months = models.PositiveSmallIntegerField(default=6, blank=True, help_text=_("Months buyers can add at checkout or renew later (0 = not offered)"))
    support_extension_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
        help_text=_("Price to extend at purchase, % of licence price (empty = marketplace default)"))
    support_renewal_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
        help_text=_("Price to renew after purchase, % of licence price (empty = marketplace default)"))
    support_terms = models.TextField(blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    sales_enabled = models.BooleanField(default=True, help_text=_("Vendor can temporarily disable sales"))
    is_featured = models.BooleanField(default=False)
    is_editors_pick = models.BooleanField(default=False)
    is_subscription_eligible = models.BooleanField(default=False, help_text=_("Included in membership plans"))
    moderation_note = models.TextField(blank=True)

    sales_count = models.PositiveIntegerField(default=0, db_index=True)
    view_count = models.PositiveIntegerField(default=0)
    download_count = models.PositiveIntegerField(default=0)
    rating_avg = models.DecimalField(max_digits=3, decimal_places=2, default=Decimal("0"))
    rating_count = models.PositiveIntegerField(default=0)
    trending_score = models.FloatField(default=0, db_index=True)

    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_updated_at = models.DateTimeField(null=True, blank=True, db_index=True)
    seo_title = models.CharField(max_length=160, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["-published_at", "-created_at"]
        indexes = [models.Index(fields=["status", "-sales_count"]), models.Index(fields=["status", "-rating_avg"])]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Product, self.title, self.pk, 170)
        self.description = sanitize_html(self.description)
        if self.kind == self.Kind.API and not self.item_type:
            self.item_type = ItemType.API
        if not self.item_type and self.primary_category_id:
            self.item_type = self.primary_category.effective_item_type()
        if self.is_free:
            self.price = Decimal("0")
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("catalog:product", args=[self.slug])

    # --- pricing --------------------------------------------------------
    @property
    def on_sale(self):
        return bool(self.sale_price is not None and self.sale_price < self.price and (self.sale_ends_at is None or self.sale_ends_at > timezone.now()))

    @property
    def current_price(self):
        return self.sale_price if self.on_sale else self.price

    def licence_options(self):
        return self.licence_options_set.filter(is_enabled=True, licence_type__is_active=True).select_related("licence_type").order_by("licence_type__order")

    def price_for(self, licence_type):
        if self.is_free:
            return Decimal("0")
        opt = self.licence_options_set.filter(licence_type=licence_type, is_enabled=True).first()
        if opt and opt.price is not None:
            base = opt.price
        else:
            base = (self.price * licence_type.price_multiplier).quantize(Decimal("0.01"))
        if self.on_sale and licence_type.is_default:
            return self.sale_price
        return base

    # --- support licence --------------------------------------------------
    @property
    def offers_support_extension(self):
        return bool(self.support_months and self.support_extension_months and not self.is_free)

    def _support_percent(self, kind):
        from apps.core.models import MarketplaceSettings

        own = getattr(self, f"support_{kind}_percent")
        return own if own is not None else getattr(MarketplaceSettings.get(), f"support_{kind}_percent")

    def support_extension_price(self, licence_type):
        """Price to add `support_extension_months` at checkout (per seat)."""
        if not self.offers_support_extension:
            return Decimal("0")
        return (self.price_for(licence_type) * self._support_percent("extension") / 100).quantize(Decimal("0.01"))

    def support_renewal_price(self, licence_type):
        """Price to renew support for `support_extension_months` after purchase (per seat)."""
        if not self.offers_support_extension:
            return Decimal("0")
        return (self.price_for(licence_type) * self._support_percent("renewal") / 100).quantize(Decimal("0.01"))

    # --- versions -------------------------------------------------------
    @property
    def current_version(self):
        return self.versions.filter(status=ProductVersion.Status.APPROVED, is_current=True).first() or \
            self.versions.filter(status=ProductVersion.Status.APPROVED).order_by("-created_at").first()

    def module_list(self):
        """[(name, detail)] from 'Name - detail' lines."""
        out = []
        for line in self.modules.splitlines():
            line = line.strip("-• ").strip()
            if line:
                name, _, detail = line.partition("-") if "-" in line else line.partition(" - ")
                out.append((name.strip(), detail.strip()))
        return out

    def role_list(self):
        return [r.strip("-• ").strip() for r in self.user_roles.splitlines() if r.strip()]

    def demo_login_list(self):
        return [r.strip() for r in self.demo_logins.splitlines() if r.strip()]

    @property
    def is_system_like(self):
        return self.item_type in (ItemType.SYSTEM, ItemType.APP)

    @property
    def item_type_label(self):
        return ItemType(self.item_type).label if self.item_type else ""

    def feature_list(self):
        return [f.strip("-• ").strip() for f in self.features.splitlines() if f.strip()]

    def requirement_list(self):
        return [f.strip("-• ").strip() for f in self.requirements.splitlines() if f.strip()]

    def csv_list(self, field):
        return [x.strip() for x in (getattr(self, field) or "").split(",") if x.strip()]

    @property
    def is_purchasable(self):
        return self.status == self.Status.PUBLISHED and self.sales_enabled and self.vendor.is_active_seller

    def localized(self, language):
        """Translated listing text for `language` (falls back to the original)."""
        lang = (language or "en")[:2]
        if lang != "en":
            tr = next((t for t in self.translations.all() if t.language == lang), None)
            if tr:
                return {"title": tr.title or self.title, "short_description": tr.short_description or self.short_description,
                        "description": tr.description or self.description, "translated": True, "machine": tr.is_machine}
        return {"title": self.title, "short_description": self.short_description, "description": self.description, "translated": False}

    def publish(self):
        now = timezone.now()
        self.status = self.Status.PUBLISHED
        self.published_at = self.published_at or now
        self.last_updated_at = now
        self.save()


class ProductMedia(models.Model):
    class Kind(models.TextChoices):
        SCREENSHOT = "screenshot", _("Screenshot")
        VIDEO = "video", _("Video")
        AUDIO = "audio", _("Audio preview")

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="media")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SCREENSHOT)
    image = models.ImageField(upload_to="products/gallery/%Y/%m/", blank=True)
    file = models.FileField(upload_to="products/previews/%Y/%m/", blank=True, help_text=_("Watermarked audio/video preview"))
    url = models.URLField(blank=True)
    caption = models.CharField(max_length=200, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]


class ProductVersion(TimeStampedModel):
    class ReleaseType(models.TextChoices):
        INITIAL = "initial", _("Initial release")
        MAJOR = "major", _("Major")
        MINOR = "minor", _("Minor")
        PATCH = "patch", _("Patch / bug fix")
        SECURITY = "security", _("Security update")

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending review")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")
        WITHDRAWN = "withdrawn", _("Withdrawn")

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="versions")
    version = models.CharField(max_length=30)
    release_type = models.CharField(max_length=20, choices=ReleaseType.choices, default=ReleaseType.INITIAL)
    release_notes = models.TextField(blank=True, help_text=_("Changelog for this version"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    is_current = models.BooleanField(default=False)
    is_urgent = models.BooleanField(default=False, help_text=_("Send urgent notifications to buyers (security)"))
    compatibility_notes = models.TextField(blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    withdrawn_reason = models.TextField(blank=True)
    generated_docs = models.TextField(blank=True, help_text=_("Auto-generated installation & technical documentation (Markdown)"))
    generated_docs_by_ai = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("product", "version")

    def __str__(self):
        return f"{self.product.title} v{self.version}"

    def make_current(self):
        ProductVersion.objects.filter(product=self.product).exclude(pk=self.pk).update(is_current=False)
        self.is_current = True
        self.released_at = self.released_at or timezone.now()
        self.save(update_fields=["is_current", "released_at"])
        Product.objects.filter(pk=self.product_id).update(last_updated_at=timezone.now())


def product_file_path(instance, filename):
    return f"products/{instance.version.product_id}/{instance.version.version}/{filename}"


class ProductFile(TimeStampedModel):
    class Kind(models.TextChoices):
        MAIN = "main", _("Main download package")
        SOURCE = "source", _("Source code")
        INSTALLER = "installer", _("Installation package")
        DOCS = "documentation", _("Documentation")
        EXTRA = "extra", _("Supplementary file")

    class ScanStatus(models.TextChoices):
        PENDING = "pending", _("Pending scan")
        CLEAN = "clean", _("Clean")
        SUSPICIOUS = "suspicious", _("Suspicious - needs manual review")
        INFECTED = "infected", _("Infected")
        ERROR = "error", _("Scan error")

    version = models.ForeignKey(ProductVersion, on_delete=models.CASCADE, related_name="files")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.MAIN)
    file = models.FileField(upload_to=product_file_path, storage=protected_storage, max_length=500)
    original_name = models.CharField(max_length=255)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    licence_types = models.ManyToManyField("licensing.LicenceType", blank=True, help_text=_("Restrict to these licences (empty = all)"))
    scan_status = models.CharField(max_length=20, choices=ScanStatus.choices, default=ScanStatus.PENDING)
    scan_report = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return self.original_name

    @property
    def extension(self):
        return self.original_name.rsplit(".", 1)[-1].lower() if "." in self.original_name else ""

    def available_for(self, licence_type):
        ids = list(self.licence_types.values_list("pk", flat=True))
        return not ids or licence_type.pk in ids


class UploadSession(TimeStampedModel):
    """Chunked, resumable upload (client sends Content-Range chunks; server appends)."""

    uid = models.CharField(max_length=40, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    filename = models.CharField(max_length=255)
    total_size = models.BigIntegerField()
    received = models.BigIntegerField(default=0)
    temp_path = models.CharField(max_length=500)
    completed = models.BooleanField(default=False)


class SubmissionReview(TimeStampedModel):
    """A reviewer's decision on a product (or product version) submission."""

    class Decision(models.TextChoices):
        APPROVED = "approved", _("Approved")
        CHANGES = "changes_requested", _("Changes requested (soft reject)")
        REJECTED = "rejected", _("Rejected (hard reject)")

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="submission_reviews")
    version = models.ForeignKey(ProductVersion, null=True, blank=True, on_delete=models.SET_NULL)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=20, choices=Decision.choices)
    checklist = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True, help_text=_("Shown to the vendor"))
    internal_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]


REVIEW_CHECKLIST = [
    ("files_inspected", "Files inspected and match the description"),
    ("code_quality", "Source code inspected - acceptable quality, no obfuscation"),
    ("security", "No malware, backdoors, or known vulnerabilities"),
    ("documentation", "Documentation and installation instructions are adequate"),
    ("preview_accurate", "Previews / demo accurately represent the product"),
    ("rights", "Vendor has the right to distribute all content (assets, fonts, images licensed)"),
    ("no_duplicate", "Not a duplicate or plagiarised item"),
    ("metadata", "Title, category, tags and compatibility are accurate"),
]


class Wishlist(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlist")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="wishlisted_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "product")
        ordering = ["-created_at"]


class RecentlyViewed(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recently_viewed")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="+")
    viewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "product")
        ordering = ["-viewed_at"]


class SearchQuery(models.Model):
    term = models.CharField(max_length=200, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    results = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class ProductStat(models.Model):
    """Daily per-product counters for analytics (views, impressions, clicks, sales, downloads)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="daily_stats")
    date = models.DateField(db_index=True)
    impressions = models.PositiveIntegerField(default=0)
    views = models.PositiveIntegerField(default=0)
    add_to_cart = models.PositiveIntegerField(default=0)
    sales = models.PositiveIntegerField(default=0)
    downloads = models.PositiveIntegerField(default=0)
    revenue = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))

    class Meta:
        unique_together = ("product", "date")

    @classmethod
    def bump(cls, product, field, amount=1):
        from django.db.models import F

        today = timezone.localdate()
        obj, _ = cls.objects.get_or_create(product=product, date=today)
        cls.objects.filter(pk=obj.pk).update(**{field: F(field) + amount})


class ProductCompatibility(models.Model):
    """Declared platform support, e.g. PHP ^8.1, Laravel ^11.0, WordPress >=6.3 (tested up to 6.6)."""

    class Source(models.TextChoices):
        DETECTED = "detected", _("Detected from package")
        VENDOR = "vendor", _("Declared by author")

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="compatibility")
    technology = models.CharField(max_length=30, db_index=True)
    constraint = models.CharField(max_length=60, blank=True, help_text=_('e.g. "^8.1", ">=6.3", "^10.0 || ^11.0" (blank = any version)'))
    tested_up_to = models.CharField(max_length=20, blank=True)
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.VENDOR)
    detected_from = models.CharField(max_length=60, blank=True)

    class Meta:
        unique_together = ("product", "technology")
        ordering = ["technology"]

    def __str__(self):
        return f"{self.get_technology_display()} {self.constraint}".strip()

    def get_technology_display(self):
        from .compat import TECH_LABELS

        return TECH_LABELS.get(self.technology, self.technology)


class ProductTranslation(models.Model):
    """Localized listing text (written by the author or machine-translated with AI, then editable)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="translations")
    language = models.CharField(max_length=8, choices=settings.LANGUAGES)
    title = models.CharField(max_length=150, blank=True)
    short_description = models.CharField(max_length=280, blank=True)
    description = models.TextField(blank=True)
    is_machine = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("product", "language")

    def save(self, *args, **kwargs):
        self.description = sanitize_html(self.description)
        super().save(*args, **kwargs)


class Bundle(TimeStampedModel):
    """A vendor's discounted package of several of their own products."""

    vendor = models.ForeignKey(VendorProfile, on_delete=models.CASCADE, related_name="bundles")
    title = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, unique=True)
    description = models.TextField(blank=True)
    products = models.ManyToManyField(Product, related_name="bundles")
    licence_type = models.ForeignKey("licensing.LicenceType", null=True, blank=True, on_delete=models.SET_NULL, help_text=_("Licence granted for every item (default: Regular)"))
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("20"), validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)
    sales_count = models.PositiveIntegerField(default=0)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Bundle, self.title, self.pk, 170)
        self.description = sanitize_html(self.description)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("catalog:bundle", args=[self.slug])

    def get_licence_type(self):
        from apps.licensing.models import LicenceType

        return self.licence_type or LicenceType.objects.filter(is_default=True).first()

    def items(self):
        return [p for p in self.products.all() if p.is_purchasable and not p.is_free]

    @property
    def is_live(self):
        now = timezone.now()
        return self.is_active and (not self.starts_at or self.starts_at <= now) and (not self.ends_at or self.ends_at >= now)

    def pricing(self):
        """Individual total, bundle price, and per-product allocated prices (proportional, cents exact)."""
        from apps.core.utils import money

        lt = self.get_licence_type()
        items = self.items()
        singles = {p.pk: p.price_for(lt) for p in items}
        total = money(sum(singles.values()))
        price = money(total * (100 - self.discount_percent) / 100)
        alloc, running = {}, Decimal("0")
        for i, p in enumerate(items):
            if i == len(items) - 1:
                alloc[p.pk] = price - running
            else:
                share = money(singles[p.pk] / total * price) if total else Decimal("0")
                alloc[p.pk] = share
                running += share
        return {"items": items, "licence_type": lt, "individual_total": total, "price": price, "savings": total - price, "allocated": alloc}


class CopyrightReport(TimeStampedModel):
    class Status(models.TextChoices):
        OPEN = "open", _("Open")
        INVESTIGATING = "investigating", _("Investigating")
        UPHELD = "upheld", _("Upheld - content removed")
        DISMISSED = "dismissed", _("Dismissed")

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="copyright_reports")
    reporter_name = models.CharField(max_length=120)
    reporter_email = models.EmailField()
    original_work_url = models.URLField(blank=True)
    details = models.TextField()
    sworn_statement = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    resolution = models.TextField(blank=True)

    def __str__(self):
        return f"Copyright report on {self.product}"
