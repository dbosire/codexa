from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import make_reference


class LedgerAccount(models.Model):
    class Type(models.TextChoices):
        ASSET = "asset", _("Asset")
        LIABILITY = "liability", _("Liability")
        REVENUE = "revenue", _("Revenue")
        EXPENSE = "expense", _("Expense")
        EQUITY = "equity", _("Equity")

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    type = models.CharField(max_length=20, choices=Type.choices)
    vendor = models.OneToOneField("vendors.VendorProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="ledger_account")
    affiliate = models.OneToOneField("marketing.Affiliate", null=True, blank=True, on_delete=models.PROTECT, related_name="ledger_account")

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.name}"

    def balance(self):
        agg = self.lines.aggregate(d=Sum("debit"), c=Sum("credit"))
        d, c = agg["d"] or Decimal("0"), agg["c"] or Decimal("0")
        return d - c if self.type in (self.Type.ASSET, self.Type.EXPENSE) else c - d


PAYOUT_FIELDS = {
    # code: [(field key, label, input type, help)]
    "mpesa": [("mpesa_phone", "M-Pesa phone number", "tel", "Safaricom number registered for M-Pesa, e.g. 0712 345 678")],
    "airtel_money": [("airtel_phone", "Airtel Money number", "tel", "")],
    "bank": [("bank_name", "Bank name", "text", ""), ("account_name", "Account name", "text", "Exactly as on the account"),
             ("account_number", "Account number / IBAN", "text", ""), ("branch_code", "Branch / sort code", "text", ""),
             ("swift", "SWIFT / BIC", "text", "Needed for international transfers")],
    "paypal": [("paypal_email", "PayPal email", "email", "")],
    "payoneer": [("payoneer_email", "Payoneer email", "email", "")],
    "wise": [("wise_email", "Wise email", "email", "")],
    "stripe": [("stripe_account", "Stripe Connect account ID", "text", "Starts with acct_")],
}
REQUIRED_PAYOUT_FIELDS = {"bank": {"bank_name", "account_name", "account_number"}}


class PayoutMethod(models.Model):
    """Payout channels the marketplace offers vendors. Admins enable them and set fees; vendors choose among enabled ones."""

    class Code(models.TextChoices):
        MPESA = "mpesa", _("M-Pesa")
        AIRTEL = "airtel_money", _("Airtel Money")
        BANK = "bank", _("Bank transfer")
        PAYPAL = "paypal", _("PayPal")
        PAYONEER = "payoneer", _("Payoneer")
        WISE = "wise", _("Wise")
        STRIPE = "stripe", _("Stripe Connect")

    code = models.CharField(max_length=20, choices=Code.choices, unique=True)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    is_enabled = models.BooleanField(default=True, help_text=_("Vendors can only choose enabled methods"))
    currencies = models.CharField(max_length=60, default="USD", help_text=_("Comma separated payout currencies, e.g. KES or USD,EUR"))
    fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), help_text=_("Charged to the vendor per payout (%)"))
    fee_fixed = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"), help_text=_("Fixed fee per payout (USD)"))
    min_withdrawal = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, help_text=_("Empty = marketplace minimum"))
    max_withdrawal = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text=_("Per payout limit (USD), e.g. M-Pesa B2C limits"))
    processing_time = models.CharField(max_length=60, default="1–2 business days")
    supports_automatic = models.BooleanField(default=False, help_text=_("Can be sent automatically through an API (e.g. M-Pesa B2C)"))
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    def currency_list(self):
        return [c.strip().upper() for c in self.currencies.split(",") if c.strip()]

    def fields(self):
        return PAYOUT_FIELDS.get(self.code, [])

    def fee_for(self, amount):
        from apps.core.utils import money

        return money(Decimal(amount) * self.fee_percent / 100 + self.fee_fixed)

    def minimum(self):
        from apps.core.models import MarketplaceSettings

        return self.min_withdrawal if self.min_withdrawal is not None else MarketplaceSettings.get().min_withdrawal_amount

    @classmethod
    def enabled(cls):
        return cls.objects.filter(is_enabled=True)

    @classmethod
    def seed_defaults(cls):
        defaults = [
            ("mpesa", "M-Pesa", "Straight to your phone via M-Pesa B2C", True, "KES", "0", "0", "Minutes (automatic)", True, "1500"),
            ("bank", "Bank transfer", "Local (KES) or international (USD/EUR) bank account", True, "KES,USD,EUR", "0", "1", "1–3 business days", False, None),
            ("paypal", "PayPal", "Paid to your PayPal email", True, "USD,EUR,GBP", "2", "0", "1 business day", False, None),
            ("payoneer", "Payoneer", "Paid to your Payoneer account", False, "USD,EUR", "0", "3", "1–2 business days", False, None),
            ("wise", "Wise", "Low-cost international transfer", False, "USD,EUR,GBP,KES", "0.5", "0", "1–2 business days", False, None),
            ("airtel_money", "Airtel Money", "Mobile money via Airtel", False, "KES,UGX,TZS", "0", "0", "Same day", False, "1500"),
            ("stripe", "Stripe Connect", "Paid to your connected Stripe account", False, "USD,EUR,GBP", "0.25", "0.25", "2 business days", True, None),
        ]
        for i, (code, name, desc, enabled, cur, pct, fixed, eta, auto, max_w) in enumerate(defaults):
            cls.objects.get_or_create(code=code, defaults={
                "name": name, "description": desc, "is_enabled": enabled, "currencies": cur, "fee_percent": Decimal(pct), "fee_fixed": Decimal(fixed),
                "processing_time": eta, "supports_automatic": auto, "max_withdrawal": Decimal(max_w) if max_w else None, "order": i})


class JournalEntry(models.Model):
    """Immutable double-entry transaction. Corrections are made with reversing entries only."""

    reference = models.CharField(max_length=40, unique=True, editable=False)
    kind = models.CharField(max_length=30, db_index=True)
    description = models.CharField(max_length=255)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.PROTECT, related_name="journal_entries")
    payment = models.ForeignKey("payments.Payment", null=True, blank=True, on_delete=models.PROTECT, related_name="journal_entries")
    withdrawal = models.ForeignKey("finance.Withdrawal", null=True, blank=True, on_delete=models.PROTECT, related_name="journal_entries")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "journal entries"

    def __str__(self):
        return f"{self.reference} {self.description}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Posted journal entries are immutable.")
        self.reference = self.reference or make_reference("JE")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Journal entries cannot be deleted; post a reversing entry.")


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    memo = models.CharField(max_length=255, blank=True)

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Posted journal lines are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Journal lines cannot be deleted.")


class CommissionRule(TimeStampedModel):
    """Most specific active rule wins: vendor+category > vendor > category > exclusivity > global."""

    class Scope(models.TextChoices):
        GLOBAL = "global", _("Global default")
        EXCLUSIVE = "exclusive", _("Exclusive vendors")
        NON_EXCLUSIVE = "non_exclusive", _("Non-exclusive vendors")
        CATEGORY = "category", _("Category")
        VENDOR = "vendor", _("Vendor")
        VENDOR_CATEGORY = "vendor_category", _("Vendor + category")

    PRIORITY = {"vendor_category": 60, "vendor": 50, "category": 40, "exclusive": 30, "non_exclusive": 30, "global": 10}

    name = models.CharField(max_length=100)
    scope = models.CharField(max_length=20, choices=Scope.choices)
    vendor = models.ForeignKey("vendors.VendorProfile", null=True, blank=True, on_delete=models.CASCADE)
    category = models.ForeignKey("catalog.Category", null=True, blank=True, on_delete=models.CASCADE)
    rate = models.DecimalField(max_digits=5, decimal_places=2, help_text=_("Marketplace commission %"))
    is_active = models.BooleanField(default=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.name}: {self.rate}%"


class VendorEarning(TimeStampedModel):
    """Per order-item earning; drives pending / available / paid balances."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending (settlement period)")
        AVAILABLE = "available", _("Available")
        ON_HOLD = "on_hold", _("On hold (dispute)")
        PAID = "paid", _("Paid out")
        REVERSED = "reversed", _("Reversed (refund/chargeback)")

    vendor = models.ForeignKey("vendors.VendorProfile", on_delete=models.PROTECT, related_name="earnings")
    order_item = models.OneToOneField("orders.OrderItem", on_delete=models.PROTECT, related_name="earning")
    gross = models.DecimalField(max_digits=12, decimal_places=2)
    commission = models.DecimalField(max_digits=12, decimal_places=2)
    net = models.DecimalField(max_digits=12, decimal_places=2)
    adjustments = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), help_text=_("Negative for refunds/chargebacks"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    available_at = models.DateTimeField(db_index=True)
    withdrawal = models.ForeignKey("finance.Withdrawal", null=True, blank=True, on_delete=models.SET_NULL, related_name="earnings")

    class Meta:
        ordering = ["-created_at"]

    @property
    def payable(self):
        return self.net + self.adjustments


class Withdrawal(TimeStampedModel):
    class Status(models.TextChoices):
        REQUESTED = "requested", _("Requested")
        APPROVED = "approved", _("Approved")
        PROCESSING = "processing", _("Processing")
        PAID = "paid", _("Paid")
        REJECTED = "rejected", _("Rejected")
        FAILED = "failed", _("Failed")

    reference = models.CharField(max_length=40, unique=True, editable=False)
    vendor = models.ForeignKey("vendors.VendorProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="withdrawals")
    affiliate = models.ForeignKey("marketing.Affiliate", null=True, blank=True, on_delete=models.PROTECT, related_name="withdrawals")
    amount = models.DecimalField(max_digits=12, decimal_places=2, help_text=_("Base currency"))
    payout_currency = models.CharField(max_length=3, default="USD")
    amount_payout = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"), help_text=_("What the vendor receives, after fees, in the payout currency"))
    fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"), help_text=_("Payout fee in base currency"))
    is_automatic = models.BooleanField(default=False, help_text=_("Created by the vendor's payout schedule"))
    method = models.CharField(max_length=20)
    destination = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    provider_reference = models.CharField(max_length=120, blank=True)
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    processed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} {self.amount}"

    @property
    def method_name(self):
        return dict(PayoutMethod.Code.choices).get(self.method, self.method)

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = make_reference("WD")
        super().save(*args, **kwargs)
