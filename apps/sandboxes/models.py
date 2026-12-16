import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


def _sandbox_secret():
    return "sbx_" + secrets.token_hex(24)


class SandboxConfig(models.Model):
    """How a product provisions private, temporary demo environments for prospective buyers."""

    class Provider(models.TextChoices):
        WEBHOOK = "webhook", _("My server creates instances (signed webhook)")
        SHARED = "shared", _("Shared demo with credentials that reset")

    product = models.OneToOneField("catalog.Product", on_delete=models.CASCADE, related_name="sandbox")
    provider = models.CharField(max_length=20, choices=Provider.choices, default=Provider.WEBHOOK)
    is_enabled = models.BooleanField(default=False)
    endpoint_url = models.URLField(blank=True, help_text=_("Webhook provider: HTTPS endpoint that creates/destroys instances"))
    secret = models.CharField(max_length=64, default=_sandbox_secret, editable=False)
    shared_url = models.URLField(blank=True)
    shared_username = models.CharField(max_length=80, blank=True)
    shared_password = models.CharField(max_length=120, blank=True)
    ttl_minutes = models.PositiveSmallIntegerField(default=60, help_text=_("How long each sandbox lives (15–240)"))
    max_concurrent = models.PositiveSmallIntegerField(default=20)
    instructions = models.TextField(blank=True, help_text=_("What buyers should try, shown with the credentials"))
    launches = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Sandbox for {self.product}"

    def active_sessions(self):
        return self.sessions.filter(status__in=["provisioning", "ready"], expires_at__gt=timezone.now())


class SandboxSession(models.Model):
    class Status(models.TextChoices):
        PROVISIONING = "provisioning", _("Starting")
        READY = "ready", _("Ready")
        FAILED = "failed", _("Failed")
        EXPIRED = "expired", _("Expired")
        TERMINATED = "terminated", _("Ended early")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    config = models.ForeignKey(SandboxConfig, on_delete=models.CASCADE, related_name="sessions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sandbox_sessions")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROVISIONING, db_index=True)
    url = models.URLField(blank=True, max_length=500)
    username = models.CharField(max_length=120, blank=True)
    password = models.CharField(max_length=200, blank=True, help_text=_("Temporary demo credential; cleared on expiry"))
    provider_ref = models.CharField(max_length=120, blank=True)
    expires_at = models.DateTimeField(db_index=True)
    error = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def seconds_left(self):
        return max(0, int((self.expires_at - timezone.now()).total_seconds()))
