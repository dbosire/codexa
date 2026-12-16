from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.core.utils import client_ip
from apps.messaging.services import notify
from apps.orders.models import OrderItem

from .models import Review, ReviewReply, ReviewReport, ReviewVote
from .services import SUSPICION_THRESHOLD, score_review


@login_required
@require_POST
def submit(request, item_id):
    item = get_object_or_404(OrderItem, pk=item_id, order__user=request.user, order__status__in=["paid", "partially_refunded"])
    try:
        rating = int(request.POST.get("rating", 0))
    except ValueError:
        rating = 0
    body = (request.POST.get("body") or "").strip()
    if not (1 <= rating <= 5) or not body:
        messages.error(request, "Please choose a rating and write a short review.")
        return redirect(item.product)
    review = Review.objects.filter(order_item=item).first()
    if review:
        if review.edit_count >= 3:
            messages.error(request, "You've reached the edit limit for this review.")
            return redirect(item.product)
        review.edit_count += 1
    else:
        review = Review(order_item=item, product=item.product, user=request.user, ip_address=client_ip(request))
    review.rating = rating
    review.rating_reason = request.POST.get("rating_reason", "")[:30]
    review.title = request.POST.get("title", "")[:120]
    review.body = body[:5000]
    review.save()
    review.suspicion_score, review.suspicion_reasons = score_review(review)
    review.status = Review.Status.PENDING if review.suspicion_score >= SUSPICION_THRESHOLD else Review.Status.PUBLISHED
    review.save(update_fields=["suspicion_score", "suspicion_reasons", "status"])
    Review.refresh_product_rating(item.product)
    notify(item.vendor.user, "new_review", {"review": review}, url=item.product.get_absolute_url() + "#reviews")
    if review.status == Review.Status.PUBLISHED:
        from apps.api.webhooks import emit

        emit("review.created", item.vendor.user, {"review_id": review.pk, "product": {"id": item.product_id, "title": item.product_title}, "rating": review.rating, "title": review.title, "body": review.body, "edited": review.edit_count > 0})
    messages.success(request, "Thanks for your review!" if review.status == "published" else "Thanks! Your review will appear after moderation.")
    return redirect(item.product.get_absolute_url() + "#reviews")


@login_required
@require_POST
def reply(request, review_id):
    review = get_object_or_404(Review, pk=review_id, product__vendor__user=request.user)
    body = (request.POST.get("body") or "").strip()
    if body:
        ReviewReply.objects.update_or_create(review=review, defaults={"author": request.user, "body": body[:3000]})
        notify(review.user, "new_review", {"review": review}, url=review.product.get_absolute_url() + "#reviews")
        messages.success(request, "Reply posted.")
    return redirect(request.META.get("HTTP_REFERER") or review.product.get_absolute_url())


@login_required
@require_POST
def vote(request, review_id):
    review = get_object_or_404(Review, pk=review_id, status="published")
    helpful = request.POST.get("helpful") == "1"
    if review.user_id != request.user.pk:
        obj, created = ReviewVote.objects.get_or_create(review=review, user=request.user, defaults={"helpful": helpful})
        if created:
            Review.objects.filter(pk=review.pk).update(**{("helpful_count" if helpful else "unhelpful_count"): F("helpful_count" if helpful else "unhelpful_count") + 1})
    review.refresh_from_db()
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"helpful": review.helpful_count, "unhelpful": review.unhelpful_count})
    return redirect(review.product.get_absolute_url() + "#reviews")


@login_required
@require_POST
def report(request, review_id):
    review = get_object_or_404(Review, pk=review_id)
    ReviewReport.objects.get_or_create(review=review, reporter=request.user, defaults={"reason": request.POST.get("reason", "Inappropriate")[:255]})
    messages.success(request, "Thanks - our moderators will take a look.")
    return redirect(review.product.get_absolute_url() + "#reviews")
