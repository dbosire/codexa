"""Lightweight rule-based fraud scoring (0–100). Orders ≥ 70 are flagged for manual review."""
from datetime import timedelta

from django.utils import timezone

FLAG_THRESHOLD = 70


def score_order(order):
    from apps.orders.models import Order

    score = 0
    hour_ago = timezone.now() - timedelta(hours=1)
    if order.ip_address:
        recent_ip = Order.objects.filter(ip_address=order.ip_address, created_at__gte=hour_ago).count()
        if recent_ip > 5:
            score += 30
        failed_ip = Order.objects.filter(ip_address=order.ip_address, status="failed", created_at__gte=hour_ago).count()
        if failed_ip >= 3:
            score += 30
    if Order.objects.filter(email=order.email, status__in=["disputed", "refunded"]).exists():
        score += 25
    if order.total and order.total > 1000:
        score += 15
    if not order.user_id:
        score += 5
    if order.items.values("vendor__user").filter(vendor__user=order.user_id).exists():
        score += 40  # vendor buying own product (rating/sales manipulation)
    return min(score, 100)


def vendor_risk_signals(vendor):
    """Signals for suspicious vendor activity shown on the admin dashboard."""
    from apps.orders.models import OrderItem

    signals = []
    since = timezone.now() - timedelta(days=30)
    items = OrderItem.objects.filter(vendor=vendor, created_at__gte=since, order__status="paid")
    total = items.count()
    if total:
        refunded = OrderItem.objects.filter(vendor=vendor, created_at__gte=since, status__in=["refunded", "disputed"]).count()
        if refunded / total > 0.2:
            signals.append(f"High refund/dispute rate {refunded}/{total}")
        buyers = items.values("order__email").distinct().count()
        if total > 10 and buyers < total * 0.3:
            signals.append("Many sales to few buyers")
    return signals
