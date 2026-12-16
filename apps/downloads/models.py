import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.utils import hash_token


class DownloadToken(models.Model):
    """Single-purpose, time-limited token. Only its hash is stored."""

    token_hash = models.CharField(max_length=64, unique=True)
    licence = models.ForeignKey("licensing.Licence", on_delete=models.CASCADE, related_name="download_tokens")
    product_file = models.ForeignKey("catalog.ProductFile", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    expires_at = models.DateTimeField()
    max_uses = models.PositiveSmallIntegerField(default=5, help_text="Allows resumed/ranged requests")
    uses = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    @classmethod
    def issue(cls, licence, product_file, user=None, ip=None):
        from apps.core.models import MarketplaceSettings

        raw = secrets.token_urlsafe(32)
        ttl = MarketplaceSettings.get().download_link_ttl_minutes
        cls.objects.create(
            token_hash=hash_token(raw), licence=licence, product_file=product_file, user=user, ip_address=ip,
            expires_at=timezone.now() + timedelta(minutes=ttl),
        )
        return raw

    @property
    def is_valid(self):
        return self.expires_at > timezone.now() and self.uses < self.max_uses


class DownloadLog(models.Model):
    licence = models.ForeignKey("licensing.Licence", on_delete=models.CASCADE, related_name="download_logs")
    product_file = models.ForeignKey("catalog.ProductFile", on_delete=models.SET_NULL, null=True)
    version = models.CharField(max_length=30, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    ip_address = models.GenericIPAddressField(null=True, blank=True, help_text="Retained per data retention policy")
    user_agent = models.CharField(max_length=255, blank=True)
    bytes_range = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
