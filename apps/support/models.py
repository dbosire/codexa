from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import make_reference
from apps.core.validators import validate_attachment
from apps.vendors.models import protected_storage


class Ticket(TimeStampedModel):
    class Category(models.TextChoices):
        TECHNICAL = "technical", _("Technical / installation")
        BUG = "bug", _("Bug report")
        CUSTOMIZATION = "customization", _("Customisation question")
        LICENSING = "licensing", _("Licensing")
        BILLING = "billing", _("Billing / payment")
        ACCOUNT = "account", _("Account")
        OTHER = "other", _("Other")

    class Priority(models.TextChoices):
        LOW = "low", _("Low")
        NORMAL = "normal", _("Normal")
        HIGH = "high", _("High")
        URGENT = "urgent", _("Urgent")

    class Status(models.TextChoices):
        OPEN = "open", _("Open")
        AWAITING_VENDOR = "awaiting_vendor", _("Awaiting vendor")
        AWAITING_CUSTOMER = "awaiting_customer", _("Awaiting customer")
        ESCALATED = "escalated", _("Escalated to Codexa")
        RESOLVED = "resolved", _("Resolved")
        CLOSED = "closed", _("Closed")

    number = models.CharField(max_length=32, unique=True, editable=False)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tickets")
    vendor = models.ForeignKey("vendors.VendorProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="tickets")
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.SET_NULL)
    licence = models.ForeignKey("licensing.Licence", null=True, blank=True, on_delete=models.SET_NULL)
    subject = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.TECHNICAL)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_tickets")
    within_support_period = models.BooleanField(default=True)
    last_activity_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_activity_at"]

    def __str__(self):
        return f"{self.number} {self.subject}"

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = make_reference("TKT")
        super().save(*args, **kwargs)


class TicketMessage(TimeStampedModel):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField()
    attachment = models.FileField(upload_to="support/%Y/%m/", blank=True, storage=protected_storage, validators=[validate_attachment])
    is_internal = models.BooleanField(default=False, help_text=_("Internal note - staff/vendor only"))

    class Meta:
        ordering = ["created_at"]


class Dispute(TimeStampedModel):
    """Refund requests, complaints and chargebacks between buyers and vendors."""

    class Kind(models.TextChoices):
        REFUND = "refund", _("Refund request")
        COMPLAINT = "complaint", _("Complaint")
        CHARGEBACK = "chargeback", _("Chargeback")

    class Reason(models.TextChoices):
        NOT_AS_DESCRIBED = "not_as_described", _("Item not as described")
        BROKEN = "broken", _("Item doesn't work / has bugs")
        SECURITY = "security", _("Security vulnerability")
        NO_SUPPORT = "no_support", _("Vendor not providing promised support")
        DUPLICATE = "duplicate", _("Accidental / duplicate purchase")
        OTHER = "other", _("Other")

    class Status(models.TextChoices):
        OPEN = "open", _("Open - awaiting vendor")
        VENDOR_RESPONDED = "vendor_responded", _("Vendor responded")
        ESCALATED = "escalated", _("Escalated to Codexa")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")
        REFUNDED = "refunded", _("Refunded")
        CLOSED = "closed", _("Closed")

    number = models.CharField(max_length=32, unique=True, editable=False)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.REFUND)
    order_item = models.ForeignKey("orders.OrderItem", on_delete=models.PROTECT, related_name="disputes")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="disputes")
    reason_code = models.CharField(max_length=30, choices=Reason.choices, default=Reason.OTHER)
    reason = models.TextField()
    evidence = models.FileField(upload_to="disputes/%Y/%m/", blank=True, storage=protected_storage, validators=[validate_attachment])
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"), help_text=_("Requested amount (base currency)"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    vendor_response = models.TextField(blank=True)
    vendor_responded_at = models.DateTimeField(null=True, blank=True)
    resolution = models.TextField(blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = make_reference("DSP")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.number} {self.get_kind_display()}"


class KnowledgeBaseArticle(TimeStampedModel):
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    section = models.CharField(max_length=60, default="General", help_text=_("e.g. Buying, Selling, Licensing, Payments"))
    body = models.TextField()
    audience = models.CharField(max_length=20, default="all", choices=[("all", "Everyone"), ("buyers", "Buyers"), ("vendors", "Vendors")])
    is_published = models.BooleanField(default=True)
    views = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["section", "title"]

    def __str__(self):
        return self.title
