"""Switch the marketplace to a uniform 60:40 (vendor:platform) revenue share and create default payout methods.

Past orders keep the commission they were sold at (journal entries are immutable); the new share applies to new sales.
"""
from decimal import Decimal

from django.db import migrations


def forwards(apps, schema_editor):
    MarketplaceSettings = apps.get_model("core", "MarketplaceSettings")
    CommissionRule = apps.get_model("finance", "CommissionRule")
    PayoutMethod = apps.get_model("finance", "PayoutMethod")

    MarketplaceSettings.objects.update(default_commission_rate=Decimal("40"), exclusive_commission_rate=Decimal("40"))
    CommissionRule.objects.filter(scope__in=["exclusive", "non_exclusive"]).update(is_active=False)
    rule = CommissionRule.objects.filter(scope="global", vendor=None, category=None).first()
    if rule:
        rule.rate, rule.is_active, rule.name = Decimal("40"), True, "Standard revenue share (60:40)"
        rule.save()
    else:
        CommissionRule.objects.create(scope="global", name="Standard revenue share (60:40)", rate=Decimal("40"), is_active=True)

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
        PayoutMethod.objects.get_or_create(code=code, defaults={
            "name": name, "description": desc, "is_enabled": enabled, "currencies": cur, "fee_percent": Decimal(pct), "fee_fixed": Decimal(fixed),
            "processing_time": eta, "supports_automatic": auto, "max_withdrawal": Decimal(max_w) if max_w else None, "order": i})


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0003_payoutmethod_withdrawal_fee_withdrawal_is_automatic_and_more"),
        ("core", "0003_alter_marketplacesettings_default_commission_rate_and_more"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
