import uuid
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class User(AbstractUser):
    """A single account can buy, sell (once approved as a vendor), and act as an affiliate."""

    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        SUSPENDED = "suspended", _("Suspended")
        DEACTIVATED = "deactivated", _("Deactivated")
        DELETED = "deleted", _("Deleted (anonymised)")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    email = models.EmailField(_("email address"), unique=True)
    phone = models.CharField(max_length=20, unique=True, null=True, blank=True, help_text=_("E.164 format, e.g. +254712345678"))
    phone_verified = models.BooleanField(default=False)
    avatar = models.ImageField(upload_to="avatars/%Y/%m/", blank=True)
    display_name = models.CharField(max_length=80, blank=True)
    bio = models.TextField(blank=True, max_length=2000)
    website = models.URLField(blank=True)
    social_links = models.JSONField(default=dict, blank=True, help_text=_('{"github": "...", "x": "...", "linkedin": "..."}'))
    country = models.CharField(max_length=2, blank=True)
    city = models.CharField(max_length=80, blank=True)
    preferred_currency = models.CharField(max_length=3, default="USD")
    preferred_language = models.CharField(max_length=8, default="en")
    account_status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    status_reason = models.CharField(max_length=255, blank=True)
    session_epoch = models.PositiveIntegerField(default=0, help_text=_("Increment to force logout on all devices"))
    terms_accepted_version = models.CharField(max_length=20, blank=True)
    marketing_consent = models.BooleanField(default=False)
    deactivated_at = models.DateTimeField(null=True, blank=True)

    REQUIRED_FIELDS = ["email"]

    def __str__(self):
        return self.display_name or self.get_full_name() or self.email

    @property
    def name(self):
        return str(self)

    @property
    def is_vendor(self):
        vp = getattr(self, "vendor_profile", None)
        return bool(vp and vp.status == "approved" and vp.can_sell)

    @property
    def has_vendor_application(self):
        return hasattr(self, "vendor_profile")

    @property
    def is_affiliate(self):
        aff = getattr(self, "affiliate", None)
        return bool(aff and aff.status == "approved")

    def has_role(self, group_name):
        return self.is_superuser or self.groups.filter(name=group_name).exists()

    @property
    def is_reviewer(self):
        return self.is_staff and (self.is_superuser or self.groups.filter(name__in=["Reviewers", "Moderators"]).exists())

    def unread_message_count(self):
        from apps.messaging.models import Participant

        total = 0
        for p in Participant.objects.filter(user=self).select_related("conversation"):
            total += p.unread_count()
        return total

    def force_logout(self):
        self.session_epoch += 1
        self.save(update_fields=["session_epoch"])

    def anonymise(self):
        """Right-to-erasure: remove personal data while keeping financial records intact."""
        self.email = f"deleted-{self.uid}@deleted.codexa"
        self.username = f"deleted-{self.uid.hex[:12]}"
        self.first_name = self.last_name = self.display_name = self.bio = self.website = self.city = ""
        self.phone = None
        self.social_links = {}
        self.avatar = None
        self.account_status = self.Status.DELETED
        self.is_active = False
        self.deactivated_at = timezone.now()
        self.set_unusable_password()
        self.save()


class NotificationPreference(TimeStampedModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="notification_prefs")
    email_orders = models.BooleanField(default=True)
    email_product_updates = models.BooleanField(default=True)
    email_messages = models.BooleanField(default=True)
    email_reviews = models.BooleanField(default=True)
    email_support = models.BooleanField(default=True)
    email_marketing = models.BooleanField(default=False)
    sms_transactions = models.BooleanField(default=True)
    sms_marketing = models.BooleanField(default=False)
    push_enabled = models.BooleanField(default=False)

    def allows(self, channel, category):
        return getattr(self, f"{channel}_{category}", True)


class PhoneVerification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="phone_verifications")
    phone = models.CharField(max_length=20)
    code_hash = models.CharField(max_length=128)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    MAX_ATTEMPTS = 5

    @classmethod
    def issue(cls, user, phone):
        import secrets

        code = f"{secrets.randbelow(1_000_000):06d}"
        obj = cls.objects.create(
            user=user, phone=phone, code_hash=make_password(code), expires_at=timezone.now() + timedelta(minutes=10)
        )
        return obj, code

    def verify_code(self, code):
        if self.verified_at or self.attempts >= self.MAX_ATTEMPTS or timezone.now() > self.expires_at:
            return False
        self.attempts += 1
        ok = check_password(code, self.code_hash)
        if ok:
            self.verified_at = timezone.now()
        self.save(update_fields=["attempts", "verified_at"])
        return ok
