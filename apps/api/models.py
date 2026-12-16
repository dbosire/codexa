import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.utils import hash_token

SCOPES = [
    ("catalog:read", "Read products & categories"),
    ("licences:verify", "Verify / activate licences for my products"),
    ("orders:read", "Read my orders / sales"),
    ("vendor:write", "Manage my products"),
    ("downloads:authorize", "Authorise downloads for my purchases"),
]


class APIKey(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(max_length=80)
    prefix = models.CharField(max_length=12, unique=True)
    key_hash = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField(default=list)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.name} ({self.prefix}…)"

    @classmethod
    def create_key(cls, user, name, scopes):
        prefix = "cdx_" + secrets.token_hex(4)
        raw = f"{prefix}.{secrets.token_urlsafe(32)}"
        obj = cls.objects.create(user=user, name=name, prefix=prefix, key_hash=hash_token(raw), scopes=scopes)
        return obj, raw

    @property
    def is_valid(self):
        return not self.revoked and (self.expires_at is None or self.expires_at > timezone.now())


class APIRequestLog(models.Model):
    key = models.ForeignKey(APIKey, null=True, blank=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=300)
    status_code = models.PositiveSmallIntegerField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


def _webhook_secret():
    return "whsec_" + secrets.token_hex(24)


class WebhookEndpoint(TimeStampedModel):
    """Outbound webhooks for vendors/integrators (sale.created, licence.revoked, product.updated...)."""

    EVENTS = [
        ("sale.created", "A buyer purchased one of your items"),
        ("refund.created", "A sale of yours was refunded"),
        ("licence.activated", "A licence for your item was activated on a domain"),
        ("licence.revoked", "A licence was revoked, suspended or refunded"),
        ("product.approved", "Your item was approved and published"),
        ("product.updated", "A new version of your item went live"),
        ("review.created", "A buyer reviewed your item"),
    ]
    DISABLE_AFTER_FAILURES = 20

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="webhook_endpoints")
    url = models.URLField(max_length=500)
    description = models.CharField(max_length=120, blank=True)
    secret = models.CharField(max_length=64, default=_webhook_secret)
    events = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    failures = models.PositiveIntegerField(default=0, help_text="Consecutive failed deliveries")
    disabled_reason = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return self.url

    def subscribed_to(self, event):
        return event in self.events or "*" in self.events


class WebhookDelivery(models.Model):
    RETRY_SCHEDULE = [60, 300, 1800, 7200, 21600, 86400]  # seconds after each failed attempt

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    endpoint = models.ForeignKey(WebhookEndpoint, on_delete=models.CASCADE, related_name="deliveries")
    event = models.CharField(max_length=40)
    payload = models.JSONField()
    status_code = models.PositiveSmallIntegerField(null=True)
    response = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    delivered = models.BooleanField(default=False)
    next_attempt_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
