from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.validators import validate_attachment
from apps.vendors.models import protected_storage


class Conversation(TimeStampedModel):
    subject = models.CharField(max_length=200)
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.SET_NULL)
    is_reported = models.BooleanField(default=False)
    report_reason = models.CharField(max_length=255, blank=True)
    last_message_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-last_message_at"]

    def __str__(self):
        return self.subject

    def other_participants(self, user):
        return [p.user for p in self.participants.select_related("user") if p.user_id != user.pk]


class Participant(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversation_memberships")
    last_read_at = models.DateTimeField(null=True, blank=True)
    archived = models.BooleanField(default=False)

    class Meta:
        unique_together = ("conversation", "user")

    def unread_count(self):
        qs = self.conversation.messages.exclude(sender_id=self.user_id)
        if self.last_read_at:
            qs = qs.filter(created_at__gt=self.last_read_at)
        return qs.count()


class Message(TimeStampedModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField(max_length=10000)
    attachment = models.FileField(upload_to="messages/%Y/%m/", blank=True, storage=protected_storage, validators=[validate_attachment])

    class Meta:
        ordering = ["created_at"]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    key = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    url = models.CharField(max_length=500, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class NotificationTemplate(TimeStampedModel):
    """Admin-editable templates. Body uses Django template syntax, e.g. {{ order.number }}."""

    class Channel(models.TextChoices):
        IN_APP = "in_app", _("In-app")
        EMAIL = "email", _("Email")
        SMS = "sms", _("SMS")

    key = models.CharField(max_length=60)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    category = models.CharField(max_length=20, default="orders", help_text=_("Maps to user preference: orders, product_updates, messages, reviews, support, marketing, transactions"))
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ("key", "channel")

    def __str__(self):
        return f"{self.key} [{self.channel}]"


class Announcement(TimeStampedModel):
    class Audience(models.TextChoices):
        ALL = "all", _("Everyone")
        VENDORS = "vendors", _("Vendors")
        CUSTOMERS = "customers", _("Customers")

    title = models.CharField(max_length=200)
    body = models.TextField()
    audience = models.CharField(max_length=20, choices=Audience.choices, default=Audience.ALL)
    is_published = models.BooleanField(default=False)
    publish_at = models.DateTimeField(default=timezone.now)
    send_notification = models.BooleanField(default=True)
    sent = models.BooleanField(default=False)

    class Meta:
        ordering = ["-publish_at"]

    def __str__(self):
        return self.title


class SMSLog(models.Model):
    phone = models.CharField(max_length=20)
    message = models.CharField(max_length=480)
    status = models.CharField(max_length=30, default="queued")
    provider_response = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
