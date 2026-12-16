"""Review manipulation heuristics."""
from datetime import timedelta

from django.utils import timezone

SUSPICION_THRESHOLD = 50


def score_review(review):
    from .models import Review

    reasons, score = [], 0
    vendor_user_id = review.product.vendor.user_id
    if review.user_id == vendor_user_id:
        score += 100
        reasons.append("Vendor reviewing own product")
    if review.ip_address:
        same_ip = Review.objects.filter(product=review.product, ip_address=review.ip_address).exclude(pk=review.pk).count()
        if same_ip:
            score += 40
            reasons.append(f"{same_ip} other review(s) from same IP")
    day = timezone.now() - timedelta(days=1)
    burst = Review.objects.filter(product=review.product, created_at__gte=day).count()
    if burst > 10:
        score += 20
        reasons.append("Review burst in last 24h")
    if review.order_item.unit_price == 0 and review.rating == 5:
        score += 10
        reasons.append("Free item, 5-star")
    if (timezone.now() - review.user.date_joined) < timedelta(hours=2):
        score += 20
        reasons.append("Brand-new account")
    if len(review.body) < 15:
        score += 10
        reasons.append("Very short review")
    return min(score, 100), reasons
