from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class AIUsageLog(models.Model):
    """One row per Claude call: cost control, per-vendor quotas and auditing."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_usage")
    feature = models.CharField(max_length=40, db_index=True)
    model = models.CharField(max_length=60)
    served_by = models.CharField(max_length=60, blank=True, help_text=_("Model that produced the answer (differs on fallback)"))
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=5, default=Decimal("0"))
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=255, blank=True)
    request_id = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class CodeReport(models.Model):
    """Automated quality & security review of an uploaded package (static analysis + optional AI)."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        DONE = "done", _("Complete")
        FAILED = "failed", _("Failed")

    product_file = models.OneToOneField("catalog.ProductFile", on_delete=models.CASCADE, related_name="code_report")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    score = models.PositiveSmallIntegerField(null=True, blank=True, help_text=_("0–100 overall quality & security score"))
    grade = models.CharField(max_length=2, blank=True)
    summary = models.TextField(blank=True)
    findings = models.JSONField(default=list, blank=True, help_text=_("[{severity, category, file, line, title, detail, recommendation, source}]"))
    dependencies = models.JSONField(default=list, blank=True, help_text=_("[{ecosystem, name, version, manifest}]"))
    vulnerabilities = models.JSONField(default=list, blank=True, help_text=_("Known CVEs/advisories from OSV.dev"))
    metrics = models.JSONField(default=dict, blank=True)
    compatibility = models.JSONField(default=list, blank=True, help_text=_("Detected platform constraints"))
    ai_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def counts(self):
        out = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
        for f in self.findings:
            out[f.get("severity", "info")] = out.get(f.get("severity", "info"), 0) + 1
        return out
