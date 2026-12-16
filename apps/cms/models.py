from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import sanitize_html


class PublishableQuerySet(models.QuerySet):
    def live(self):
        return self.filter(status="published", publish_at__lte=timezone.now())


class Page(TimeStampedModel):
    class Kind(models.TextChoices):
        STANDARD = "standard", _("Standard page")
        LEGAL = "legal", _("Legal / policy")
        VENDOR_GUIDE = "vendor_guide", _("Vendor guidelines")

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=120)
    language = models.CharField(max_length=8, default="en", choices=settings.LANGUAGES)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.STANDARD)
    body = models.TextField()
    status = models.CharField(max_length=20, choices=[("draft", "Draft"), ("published", "Published")], default="draft")
    publish_at = models.DateTimeField(default=timezone.now, help_text=_("Schedule publication"))
    version = models.CharField(max_length=20, blank=True, help_text=_("For legal docs, e.g. 2026-01"))
    seo_title = models.CharField(max_length=160, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)

    objects = PublishableQuerySet.as_manager()

    class Meta:
        unique_together = ("slug", "language")
        ordering = ["title"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        self.body = sanitize_html(self.body)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("cms:page", args=[self.slug])


class BlogPost(TimeStampedModel):
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    language = models.CharField(max_length=8, default="en", choices=settings.LANGUAGES)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    excerpt = models.CharField(max_length=300, blank=True)
    cover = models.ImageField(upload_to="blog/", blank=True)
    body = models.TextField()
    tags = models.ManyToManyField("catalog.Tag", blank=True)
    status = models.CharField(max_length=20, choices=[("draft", "Draft"), ("published", "Published")], default="draft")
    publish_at = models.DateTimeField(default=timezone.now)
    seo_title = models.CharField(max_length=160, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)

    objects = PublishableQuerySet.as_manager()

    class Meta:
        ordering = ["-publish_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        self.body = sanitize_html(self.body)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("cms:blog_detail", args=[self.slug])


class Banner(TimeStampedModel):
    class Placement(models.TextChoices):
        HOME_HERO = "home_hero", _("Homepage hero")
        HOME_PROMO = "home_promo", _("Homepage promo strip")
        CATEGORY = "category", _("Category page")
        SITEWIDE = "sitewide", _("Site-wide notice bar")

    title = models.CharField(max_length=150)
    subtitle = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="banners/", blank=True)
    link = models.CharField(max_length=500, blank=True)
    cta_label = models.CharField(max_length=40, blank=True)
    placement = models.CharField(max_length=20, choices=Placement.choices)
    category = models.ForeignKey("catalog.Category", null=True, blank=True, on_delete=models.CASCADE)
    campaign = models.ForeignKey("marketing.Campaign", null=True, blank=True, on_delete=models.SET_NULL, related_name="banners")
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order"]

    @classmethod
    def live(cls, placement):
        now = timezone.now()
        return cls.objects.filter(is_active=True, placement=placement).filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now)).filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))


class HomeSection(models.Model):
    """Configurable homepage blocks, ordered by admins."""

    class Kind(models.TextChoices):
        FEATURED = "featured", _("Featured products")
        TRENDING = "trending", _("Trending")
        NEWEST = "newest", _("New arrivals")
        EDITORS = "editors", _("Editor's picks")
        CATEGORY = "category", _("Products from a category")
        CATEGORIES = "categories", _("Featured categories grid")
        VENDORS = "vendors", _("Featured vendors")
        FREE = "free", _("Free items")

    title = models.CharField(max_length=120)
    subtitle = models.CharField(max_length=255, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    category = models.ForeignKey("catalog.Category", null=True, blank=True, on_delete=models.CASCADE)
    limit = models.PositiveSmallIntegerField(default=8)
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.title


class MenuItem(models.Model):
    menu = models.CharField(max_length=20, choices=[("header", "Header"), ("footer", "Footer")])
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    label = models.CharField(max_length=60)
    url = models.CharField(max_length=300)
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return f"{self.menu}: {self.label}"


class FAQ(models.Model):
    question = models.CharField(max_length=255)
    answer = models.TextField()
    section = models.CharField(max_length=60, default="General")
    order = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["section", "order"]
        verbose_name = "FAQ"

    def __str__(self):
        return self.question


class SEOOverride(models.Model):
    """Per-URL SEO metadata override (any path)."""

    path = models.CharField(max_length=300, unique=True)
    title = models.CharField(max_length=160, blank=True)
    description = models.CharField(max_length=300, blank=True)
    canonical = models.URLField(blank=True)
    noindex = models.BooleanField(default=False)
    og_image = models.ImageField(upload_to="seo/", blank=True)
