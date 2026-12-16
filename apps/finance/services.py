"""Commission engine, double-entry ledger postings and vendor balances.

Chart of accounts (base currency):
  1000 Gateway clearing (asset)          - money held at payment providers / bank
  2000-<vendor> Vendor payable (liability)
  2100-<affiliate> Affiliate payable (liability)
  2200 Tax payable (liability)
  2300 Refunds payable (liability)
  4000 Commission revenue (revenue)
  5000 Payment gateway fees (expense)
  5100 Affiliate commissions (expense)
  5200 Chargeback losses (expense)
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.models import MarketplaceSettings
from apps.core.utils import money

from .models import CommissionRule, JournalEntry, JournalLine, LedgerAccount, VendorEarning, Withdrawal

SYSTEM_ACCOUNTS = {
    "1000": ("Gateway clearing", "asset"),
    "2200": ("Tax payable", "liability"),
    "2300": ("Refunds payable", "liability"),
    "4000": ("Commission revenue", "revenue"),
    "4100": ("Payout fee income", "revenue"),
    "5000": ("Payment gateway fees", "expense"),
    "5100": ("Affiliate commissions", "expense"),
    "5200": ("Chargeback losses", "expense"),
}


def account(code):
    name, typ = SYSTEM_ACCOUNTS[code]
    acc, _ = LedgerAccount.objects.get_or_create(code=code, defaults={"name": name, "type": typ})
    return acc


def vendor_account(vendor):
    acc, _ = LedgerAccount.objects.get_or_create(code=f"2000-{vendor.pk}", defaults={"name": f"Vendor payable - {vendor.store_name}", "type": "liability", "vendor": vendor})
    return acc


def affiliate_account(affiliate):
    acc, _ = LedgerAccount.objects.get_or_create(code=f"2100-{affiliate.pk}", defaults={"name": f"Affiliate payable - {affiliate.user}", "type": "liability", "affiliate": affiliate})
    return acc


@transaction.atomic
def post(kind, description, lines, **links):
    """lines: [(account, debit, credit, memo)] - must balance."""
    lines = [(a, money(d), money(c), m) for a, d, c, m in lines if money(d) or money(c)]
    total_d = sum(d for _, d, _, _ in lines)
    total_c = sum(c for _, _, c, _ in lines)
    if total_d != total_c:
        raise ValueError(f"Unbalanced journal entry {description}: {total_d} != {total_c}")
    entry = JournalEntry.objects.create(kind=kind, description=description, **links)
    JournalLine.objects.bulk_create([JournalLine(entry=entry, account=a, debit=d, credit=c, memo=m) for a, d, c, m in lines])
    return entry


# --- Commission engine ------------------------------------------------------
def resolve_commission_rate(product):
    vendor = product.vendor
    if vendor.commission_rate is not None:
        return vendor.commission_rate
    now = timezone.now()
    cat_ids = [c.pk for c in product.primary_category.ancestors(include_self=True)]
    rules = CommissionRule.objects.filter(is_active=True).filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now)).filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))
    candidates = []
    for r in rules:
        if r.scope == "vendor_category" and r.vendor_id == vendor.pk and r.category_id in cat_ids:
            candidates.append(r)
        elif r.scope == "vendor" and r.vendor_id == vendor.pk:
            candidates.append(r)
        elif r.scope == "category" and r.category_id in cat_ids:
            candidates.append(r)
        elif r.scope == "exclusive" and vendor.is_exclusive:
            candidates.append(r)
        elif r.scope == "non_exclusive" and not vendor.is_exclusive:
            candidates.append(r)
        elif r.scope == "global":
            candidates.append(r)
    if candidates:
        return max(candidates, key=lambda r: CommissionRule.PRIORITY[r.scope]).rate
    for cat in reversed(product.primary_category.ancestors(include_self=True)):
        if cat.commission_rate is not None:
            return cat.commission_rate
    s = MarketplaceSettings.get()
    return s.exclusive_commission_rate if vendor.is_exclusive else s.default_commission_rate


# --- Postings ---------------------------------------------------------------
def post_sale(order, payment=None):
    if order.journal_entries.filter(kind="sale").exists():
        return
    settle = MarketplaceSettings.get().settlement_days
    lines = [(account("1000"), order.total, 0, f"Order {order.number}")]
    for item in order.items.select_related("vendor"):
        lines.append((vendor_account(item.vendor), 0, item.vendor_earning, item.product_title))
        lines.append((account("4000"), 0, item.commission_amount, item.product_title))
        VendorEarning.objects.get_or_create(
            order_item=item,
            defaults={
                "vendor": item.vendor, "gross": item.net_amount, "commission": item.commission_amount,
                "net": item.vendor_earning, "available_at": timezone.now() + timedelta(days=settle),
            },
        )
    lines.append((account("2200"), 0, order.tax_total, "Tax collected"))
    post("sale", f"Sale {order.number}", lines, order=order, payment=payment)
    if payment and payment.fee:
        post("gateway_fee", f"Gateway fee {payment.reference}", [(account("5000"), payment.fee, 0, payment.gateway), (account("1000"), 0, payment.fee, payment.gateway)], order=order, payment=payment)


def post_refund(item, amount, refund):
    """Refund is borne pro-rata by vendor and marketplace (commission is returned too)."""
    share = amount / (item.net_amount + item.tax) if (item.net_amount + item.tax) else Decimal("1")
    vendor_part = money(item.vendor_earning * share)
    commission_part = money(item.commission_amount * share)
    tax_part = money(amount - vendor_part - commission_part)
    post(
        "refund", f"Refund {refund.reference} on {item.order.number}",
        [
            (vendor_account(item.vendor), vendor_part, 0, item.product_title),
            (account("4000"), commission_part, 0, "Commission reversed"),
            (account("2200"), tax_part, 0, "Tax reversed"),
            (account("1000"), 0, amount, "Refund paid"),
        ],
        order=item.order, payment=refund.payment,
    )
    earning = getattr(item, "earning", None)
    if earning:
        earning.adjustments -= vendor_part
        if earning.payable <= 0:
            earning.status = VendorEarning.Status.REVERSED
        earning.save(update_fields=["adjustments", "status"])


def post_chargeback(order, payment):
    for item in order.items.all():
        earning = getattr(item, "earning", None)
        if earning and earning.status in ("pending", "available"):
            earning.status = VendorEarning.Status.ON_HOLD
            earning.save(update_fields=["status"])
    post("chargeback", f"Chargeback {order.number}", [(account("2300"), 0, order.total, "Chargeback hold"), (account("5200"), order.total, 0, "Chargeback")], order=order, payment=payment)


def post_affiliate_commission(affiliate, order, amount):
    post("affiliate", f"Affiliate commission {order.number}", [(account("5100"), amount, 0, ""), (affiliate_account(affiliate), 0, amount, "")], order=order)


# --- Balances & payouts -----------------------------------------------------
def vendor_balances(vendor):
    e = VendorEarning.objects.filter(vendor=vendor)
    pending = e.filter(status="pending").aggregate(t=Sum("net"), a=Sum("adjustments"))
    available = e.filter(status="available", withdrawal__isnull=True).aggregate(t=Sum("net"), a=Sum("adjustments"))
    on_hold = e.filter(status="on_hold").aggregate(t=Sum("net"))
    paid = Withdrawal.objects.filter(vendor=vendor, status="paid").aggregate(t=Sum("amount"))
    in_flight = Withdrawal.objects.filter(vendor=vendor, status__in=["requested", "approved", "processing"]).aggregate(t=Sum("amount"))
    lifetime = e.aggregate(g=Sum("gross"), c=Sum("commission"), n=Sum("net"), a=Sum("adjustments"))
    z = Decimal("0")
    return {
        "pending": money((pending["t"] or z) + (pending["a"] or z)),
        "available": money((available["t"] or z) + (available["a"] or z)),
        "on_hold": money(on_hold["t"] or z),
        "withdrawn": money(paid["t"] or z),
        "in_flight": money(in_flight["t"] or z),
        "gross": money(lifetime["g"] or z),
        "commission": money(lifetime["c"] or z),
        "net": money((lifetime["n"] or z) + (lifetime["a"] or z)),
    }


def release_matured():
    return VendorEarning.objects.filter(status="pending", available_at__lte=timezone.now()).update(status="available")


def payout_quote(vendor, amount):
    """What the vendor will receive for `amount` (USD) with their chosen method: fee, net, converted payout."""
    from apps.core.models import Currency

    method = vendor.payout_method_obj()
    fee = method.fee_for(amount) if method else Decimal("0")
    net = money(max(amount - fee, Decimal("0")))
    cur = Currency.objects.filter(code=vendor.payout_currency).first()
    return {"method": method, "fee": fee, "net": net, "currency": vendor.payout_currency, "payout": money(cur.from_base(net)) if cur else net}


@transaction.atomic
def request_withdrawal(vendor, amount=None, automatic=False):
    """Withdraw the whole available balance to the vendor's chosen (and currently enabled) payout method."""
    problem = vendor.payout_problem()
    if problem:
        raise ValueError(problem)
    method = vendor.payout_method_obj()
    earnings = list(VendorEarning.objects.select_for_update().filter(vendor=vendor, status="available", withdrawal__isnull=True))
    available = money(sum(e.payable for e in earnings))
    minimum = method.minimum()
    if available < minimum:
        raise ValueError(f"Minimum withdrawal for {method.name} is ${minimum}. Available: ${available}.")
    if method.max_withdrawal and available > method.max_withdrawal:
        # Pay out the oldest earnings that fit under the method's cap; the rest stays available for next time.
        earnings.sort(key=lambda e: e.available_at or e.pk)
        picked, total = [], Decimal("0")
        for e in earnings:
            if total + e.payable <= method.max_withdrawal:
                picked.append(e)
                total += e.payable
        if not picked or total < minimum:
            raise ValueError(f"{method.name} pays at most ${method.max_withdrawal} per withdrawal. Choose another method for larger payouts.")
        earnings, available = picked, money(total)
    if Withdrawal.objects.filter(vendor=vendor, status__in=["requested", "approved", "processing"]).exists():
        raise ValueError("You already have a withdrawal in progress.")
    q = payout_quote(vendor, available)
    w = Withdrawal.objects.create(
        vendor=vendor, amount=available, fee=q["fee"], method=method.code, destination=vendor.payout_destination(),
        payout_currency=vendor.payout_currency, amount_payout=q["payout"], is_automatic=automatic,
    )
    VendorEarning.objects.filter(pk__in=[e.pk for e in earnings]).update(withdrawal=w)
    return w


@transaction.atomic
def mark_withdrawal_paid(w, by, provider_reference=""):
    if w.status == "paid":
        return w
    w.status = Withdrawal.Status.PAID
    w.processed_by = by
    w.processed_at = timezone.now()
    w.provider_reference = provider_reference or w.provider_reference
    w.save()
    payable = vendor_account(w.vendor) if w.vendor else affiliate_account(w.affiliate)
    fee = w.fee or Decimal("0")
    post("payout", f"Payout {w.reference}", [
        (payable, w.amount, 0, w.method),
        (account("1000"), 0, w.amount - fee, w.method),
        (account("4100"), 0, fee, f"{w.method} payout fee"),
    ], withdrawal=w)
    if w.vendor:
        w.earnings.update(status="paid")
    return w


@transaction.atomic
def reject_withdrawal(w, by, reason):
    w.status = Withdrawal.Status.REJECTED
    w.processed_by = by
    w.processed_at = timezone.now()
    w.notes = reason
    w.save()
    w.earnings.update(withdrawal=None)


def process_automated_payout(w, by):
    """Send via the provider API for methods that support it (M-Pesa B2C). Marked paid when the provider confirms."""
    from apps.payments.gateways import get_gateway

    from .models import PayoutMethod

    method = PayoutMethod.objects.filter(code=w.method).first()
    if not method or not method.supports_automatic:
        raise ValueError(f"{w.get_method_display() if hasattr(w, 'get_method_display') else w.method} payouts are sent manually by finance.")
    ref = get_gateway(w.method).payout(w)
    w.status = Withdrawal.Status.PROCESSING
    w.provider_reference = ref
    w.processed_by = by
    w.save()
    return w


def run_scheduled_payouts(today=None):
    """Create withdrawals for vendors on a weekly (Mondays) or monthly (1st) schedule. Returns the withdrawals created."""
    from apps.vendors.models import VendorProfile

    today = today or timezone.localdate()
    due = ["weekly"] if today.weekday() == 0 else []
    if today.day == 1:
        due.append("monthly")
    created = []
    for v in VendorProfile.objects.filter(payout_schedule__in=due, status="approved"):
        if v.payout_problem():
            continue
        threshold = max(v.payout_method_obj().minimum(), v.auto_payout_minimum or Decimal("0"))
        if vendor_balances(v)["available"] < threshold:
            continue
        try:
            created.append(request_withdrawal(v, automatic=True))
        except ValueError:
            continue
    return created

def vendor_statement(vendor, start, end):
    from apps.orders.models import OrderItem

    items = OrderItem.objects.filter(vendor=vendor, order__paid_at__date__gte=start, order__paid_at__date__lte=end).select_related("order", "licence_type")
    totals = items.aggregate(gross=Sum("net_amount"), commission=Sum("commission_amount"), net=Sum("vendor_earning"), refunded=Sum("refunded_amount"))
    payouts = Withdrawal.objects.filter(vendor=vendor, status="paid", processed_at__date__gte=start, processed_at__date__lte=end)
    return {"items": items, "totals": totals, "payouts": payouts, "start": start, "end": end}
