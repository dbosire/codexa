from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Avg, Count
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class Review(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending moderation")
        PUBLISHED = "published", _("Published")
        HIDDEN = "hidden", _("Hidden")
        REMOVED = "removed", _("Removed (fraudulent)")

    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    order_item = models.OneToOneField("orders.OrderItem", on_delete=models.CASCADE, related_name="review", help_text=_("One review per purchase"))
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    rating_reason = models.CharField(max_length=30, blank=True, choices=[
        ("design", "Design quality"), ("code", "Code quality"), ("support", "Customer support"),
        ("docs", "Documentation"), ("features", "Feature availability"), ("customization", "Customizability"),
        ("bugs", "Bugs"), ("other", "Other"),
    ])
    title = models.CharField(max_length=120, blank=True)
    body = models.TextField(max_length=5000)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PUBLISHED, db_index=True)
    is_verified_purchase = models.BooleanField(default=True)
    helpful_count = models.PositiveIntegerField(default=0)
    unhelpful_count = models.PositiveIntegerField(default=0)
    edit_count = models.PositiveSmallIntegerField(default=0)
    suspicion_score = models.PositiveSmallIntegerField(default=0)
    suspicion_reasons = models.JSONField(default=list, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.rating}★ {self.product}"

    @staticmethod
    def refresh_product_rating(product):
        agg = Review.objects.filter(product=product, status=Review.Status.PUBLISHED).aggregate(a=Avg("rating"), n=Count("id"))
        product.rating_avg = round(agg["a"] or 0, 2)
        product.rating_count = agg["n"]
        product.save(update_fields=["rating_avg", "rating_count"])


class ReviewReply(TimeStampedModel):
    review = models.OneToOneField(Review, on_delete=models.CASCADE, related_name="reply")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField(max_length=3000)


class ReviewVote(models.Model):
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="votes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    helpful = models.BooleanField()

    class Meta:
        unique_together = ("review", "user")


class ReviewReport(TimeStampedModel):
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    reason = models.CharField(max_length=255)
    resolved = models.BooleanField(default=False)


class Comment(TimeStampedModel):
    """Pre-sale questions & discussion on the product page (any signed-in user)."""

    class Status(models.TextChoices):
        VISIBLE = "visible", _("Visible")
        HIDDEN = "hidden", _("Hidden")

    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="comments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="replies")
    body = models.TextField(max_length=3000)
    is_author_reply = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.VISIBLE)
    reported = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at"]
