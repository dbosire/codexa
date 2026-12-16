from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.models import MarketplaceSettings

from .models import Affiliate, Campaign, Subscription, SubscriptionPlan


def plans(request):
    current = None
    if request.user.is_authenticated:
        current = request.user.subscriptions.filter(status="active").select_related("plan").first()
    from apps.payments.gateways import available_gateways

    return render(request, "marketing/plans.html", {
        "plans": SubscriptionPlan.objects.filter(is_active=True, audience="customer"), "current": current,
        "gateways": [g for g in available_gateways() if g.code != "bank"],
    })


@login_required
@require_POST
def subscribe(request, slug):
    plan = get_object_or_404(SubscriptionPlan, slug=slug, is_active=True)
    if plan.is_free or plan.price == 0:
        from .services import activate_subscription

        sub = Subscription.objects.create(user=request.user, plan=plan)
        activate_subscription(sub)
        messages.success(request, f"You're on the {plan.name} plan.")
        return redirect("dashboard:subscriptions")
    if request.user.subscriptions.filter(plan=plan, status__in=["active", "past_due"]).exists():
        messages.info(request, f"You already have the {plan.name} plan.")
        return redirect("dashboard:subscriptions")
    sub = Subscription.objects.create(user=request.user, plan=plan)
    return _pay_for_subscription(request, sub, error_redirect="marketing:plans")


def _pay_for_subscription(request, sub, error_redirect):
    """Start an interactive payment (first period or manual renewal) for a subscription."""
    from apps.payments.gateways.base import GatewayError

    from .services import start_subscription_payment

    try:
        payment, result = start_subscription_payment(sub, request.POST.get("gateway", "stripe"), request=request, phone=request.POST.get("phone", ""))
    except (GatewayError, KeyError) as e:
        messages.error(request, f"Payment could not be started: {e}")
        return redirect(error_redirect)
    if result.kind == "redirect":
        return redirect(result.redirect_url)
    if payment.status == "succeeded":
        messages.success(request, f"{sub.plan.name} is active until {sub.current_period_end:%b %d, %Y}." if sub.current_period_end else "Payment received.")
        return redirect("dashboard:subscriptions")
    request.session[f"pay_{payment.reference}"] = {"kind": result.kind, "message": result.message, "instructions": result.instructions}
    return redirect("payments:status", reference=payment.reference)


@login_required
def renew_subscription(request, pk):
    """Manual renewal (e.g. after a failed automatic charge, or for PayPal subscribers)."""
    sub = get_object_or_404(Subscription.objects.select_related("plan"), pk=pk, user=request.user)
    if request.method == "POST":
        return _pay_for_subscription(request, sub, error_redirect="dashboard:subscriptions")
    from apps.payments.gateways import available_gateways

    return render(request, "marketing/renew.html", {"subscription": sub, "gateways": [g for g in available_gateways() if g.code != "bank"]})


@login_required
@require_POST
def resume_subscription(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user, status="active")
    sub.auto_renew = True
    sub.cancelled_at = None
    sub.save(update_fields=["auto_renew", "cancelled_at"])
    messages.success(request, "Auto-renew is back on.")
    return redirect("dashboard:subscriptions")


@login_required
@require_POST
def cancel_subscription(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    sub.auto_renew = False
    from django.utils import timezone

    sub.cancelled_at = timezone.now()
    sub.save(update_fields=["auto_renew", "cancelled_at"])
    messages.info(request, "Auto-renew is off. You keep access until the end of the current period.")
    return redirect("dashboard:subscriptions")


@login_required
def affiliate_dashboard(request):
    aff = getattr(request.user, "affiliate", None)
    if request.method == "POST" and not aff:
        aff = Affiliate.objects.create(user=request.user, website=request.POST.get("website", "")[:200], promotion_method=request.POST.get("promotion_method", "")[:2000])
        messages.success(request, "You're now a Codexa affiliate.")
        return redirect("marketing:affiliate")
    stats = None
    if aff:
        comm = aff.commissions.all()
        stats = {
            "clicks": aff.clicks.count(),
            "orders": comm.count(),
            "pending": comm.filter(status="pending").aggregate(t=Sum("amount"))["t"] or 0,
            "approved": comm.filter(status="approved").aggregate(t=Sum("amount"))["t"] or 0,
            "paid": comm.filter(status="paid").aggregate(t=Sum("amount"))["t"] or 0,
            "recent": comm.select_related("order")[:20],
            "rate": aff.commission_rate or MarketplaceSettings.get().affiliate_commission_rate,
        }
    return render(request, "marketing/affiliate.html", {"affiliate": aff, "stats": stats})


def campaign(request, slug):
    c = get_object_or_404(Campaign, slug=slug, is_active=True)
    Campaign.objects.filter(pk=c.pk).update(clicks=c.clicks + 1)
    from apps.catalog.models import Product
    from django.db.models import Q

    products = Product.objects.published()
    if c.products.exists() or c.categories.exists():
        products = products.filter(Q(pk__in=c.products.all()) | Q(primary_category__in=c.categories.all())).distinct()
    if c.vendor_id:
        products = products.filter(vendor_id=c.vendor_id)
    return render(request, "marketing/campaign.html", {"campaign": c, "products": products[:48]})
