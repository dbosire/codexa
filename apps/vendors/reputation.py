"""Vendor reputation: a transparent 0–100 score from ratings, support, satisfaction, sales, maintenance and trust.

Weights are deliberately simple and published to vendors so they know how to improve.
"""
import math
from datetime import timedelta
from statistics import median

from django.db.models import Avg, Count, Max, Q, Sum
from django.utils import timezone

WEIGHTS = {"rating": 30, "support": 20, "satisfaction": 20, "sales": 15, "maintenance": 10, "trust": 5}
PRIOR_RATING, PRIOR_WEIGHT = 4.0, 10  # Bayesian prior: new authors start near 4★ until they have reviews


def _clamp(x):
    return max(0, min(100, round(x)))


def first_response_hours(vendor, since):
    """Median hours from ticket creation to the author's first reply (last 180 days)."""
    from apps.support.models import Ticket

    hours = []
    for t in Ticket.objects.filter(vendor=vendor, created_at__gte=since).prefetch_related("messages"):
        reply = next((m for m in t.messages.all() if m.author_id == vendor.user_id and not m.is_internal), None)
        if reply:
            hours.append((reply.created_at - t.created_at).total_seconds() / 3600)
        elif (timezone.now() - t.created_at) > timedelta(days=4):
            hours.append(120.0)  # unanswered after 4 days counts as very slow
    return (median(hours), len(hours)) if hours else (None, 0)


def compute(vendor):
    from apps.catalog.models import Product
    from apps.orders.models import OrderItem
    from apps.reviews.models import Review
    from apps.support.models import Dispute, Ticket

    now = timezone.now()
    since = now - timedelta(days=180)
    rev = Review.objects.filter(product__vendor=vendor, status="published").aggregate(avg=Avg("rating"), n=Count("id"))
    n_reviews, avg = rev["n"] or 0, float(rev["avg"] or 0)
    bayes = (PRIOR_RATING * PRIOR_WEIGHT + avg * n_reviews) / (PRIOR_WEIGHT + n_reviews)
    rating = (bayes - 1) / 4 * 100

    resp_h, n_tickets = first_response_hours(vendor, since)
    if resp_h is None:
        support = 70  # neutral when there's no history
    else:
        support = 100 if resp_h <= 4 else 90 if resp_h <= 12 else 80 if resp_h <= 24 else 60 if resp_h <= 48 else 40 if resp_h <= 96 else 20
        resolved = Ticket.objects.filter(vendor=vendor, created_at__gte=since, status__in=["resolved", "closed"]).count()
        support = support * 0.8 + (resolved / max(n_tickets, 1)) * 20

    items = OrderItem.objects.filter(vendor=vendor, created_at__gte=since).exclude(order__status__in=["pending", "failed", "cancelled"])
    sold = items.count()
    bad = items.filter(Q(status__in=["refunded", "partially_refunded", "disputed"])).count()
    disputes = Dispute.objects.filter(order_item__vendor=vendor, created_at__gte=since, status__in=["approved", "refunded"]).count()
    problem_rate = (bad + disputes) / sold if sold else 0
    satisfaction = 100 - problem_rate * 400  # 5% problems → 80, 25% → 0

    total_sales = Product.objects.filter(vendor=vendor).aggregate(s=Sum("sales_count"))["s"] or 0
    sales = math.log10(total_sales + 1) / 3 * 100  # 1,000 lifetime sales = 100

    last = Product.objects.filter(vendor=vendor, status="published").aggregate(m=Max("last_updated_at"))["m"]
    days = (now - last).days if last else 9999
    maintenance = 100 if days <= 90 else 80 if days <= 180 else 60 if days <= 365 else 30

    age_days = (now - vendor.created_at).days
    trust = (50 if vendor.is_verified else 0) + min(age_days / 365, 1) * 30 + (20 if vendor.is_exclusive else 10)

    components = {k: _clamp(v) for k, v in {"rating": rating, "support": support, "satisfaction": satisfaction,
                                             "sales": sales, "maintenance": maintenance, "trust": trust}.items()}
    score = _clamp(sum(components[k] * w for k, w in WEIGHTS.items()) / sum(WEIGHTS.values()))
    if total_sales < 5 and n_reviews < 3:
        level = "New Author"
    else:
        level = "Elite Author" if score >= 88 else "Trusted Author" if score >= 75 else "Established Author" if score >= 60 else "Rising Author"
    stats = {"avg_rating": round(avg, 2), "reviews": n_reviews, "median_response_hours": round(resp_h, 1) if resp_h is not None else None,
             "tickets_180d": n_tickets, "sales_180d": sold, "problem_rate": round(problem_rate, 3), "lifetime_sales": total_sales,
             "days_since_update": days if last else None}
    return score, level, components, stats


def refresh(vendor):
    from .models import VendorReputation

    score, level, components, stats = compute(vendor)
    rep, _ = VendorReputation.objects.update_or_create(vendor=vendor, defaults={"score": score, "level": level, "components": components, "stats": stats})
    return rep


def refresh_all():
    from .models import VendorProfile

    n = 0
    for v in VendorProfile.objects.filter(status="approved"):
        refresh(v)
        n += 1
    return n
