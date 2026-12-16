from datetime import timedelta
from decimal import Decimal

from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import MarketplaceSettings
from apps.core.utils import money

from .models import Affiliate, AffiliateCommission, Campaign, Coupon, CouponRedemption, Subscription

AFFILIATE_SESSION_KEY = "affiliate_ref"


# --- Coupons ----------------------------------------------------------------
def coupon_applies_to(coupon, product):
    if coupon.scope == Coupon.Scope.MARKETPLACE:
        return True
    if coupon.scope == Coupon.Scope.VENDOR:
        return product.vendor_id == coupon.vendor_id
    if coupon.scope == Coupon.Scope.PRODUCT:
        return coupon.products.filter(pk=product.pk).exists()
    if coupon.scope == Coupon.Scope.CATEGORY:
        ids = [c.pk for c in product.primary_category.ancestors(include_self=True)]
        return coupon.categories.filter(pk__in=ids).exists()
    return False


def validate_coupon(coupon, user, items):
    now = timezone.now()
    if not coupon.is_active or coupon.starts_at > now:
        return False, "This code is not active."
    if coupon.expires_at and coupon.expires_at < now:
        return False, "This code has expired."
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        return False, "This code has reached its usage limit."
    if user and user.is_authenticated:
        if CouponRedemption.objects.filter(coupon=coupon, user=user).count() >= coupon.per_user_limit:
            return False, "You have already used this code."
        if coupon.first_purchase_only and user.orders.filter(status="paid").exists():
            return False, "This code is for first purchases only."
    eligible = [i for i in items if coupon_applies_to(coupon, i.product)]
    if not eligible:
        return False, "This code doesn't apply to items in your cart."
    if sum(i.line_total for i in eligible) < coupon.min_purchase:
        return False, f"Minimum purchase of ${coupon.min_purchase} required."
    return True, None


def coupon_discount_for_item(coupon, item, gross):
    if not coupon_applies_to(coupon, item.product):
        return Decimal("0")
    if coupon.discount_type == Coupon.DiscountType.PERCENT:
        d = gross * coupon.value / 100
        if coupon.max_discount:
            d = min(d, coupon.max_discount)
    else:
        d = min(coupon.value, gross)
    return money(d)


def redeem_coupon(order):
    if CouponRedemption.objects.filter(order=order).exists():
        return
    CouponRedemption.objects.create(coupon=order.coupon, order=order, user=order.user, email=order.email, discount=order.discount_total)
    Coupon.objects.filter(pk=order.coupon_id).update(used_count=F("used_count") + 1)


def active_campaign_for(product):
    now = timezone.now()
    cat_ids = [c.pk for c in product.primary_category.ancestors(include_self=True)]
    return (
        Campaign.objects.filter(is_active=True, starts_at__lte=now, ends_at__gte=now, discount_percent__gt=0)
        .filter(Q(vendor__isnull=True) | Q(vendor=product.vendor_id))
        .filter(Q(products=product) | Q(categories__in=cat_ids) | (Q(products__isnull=True) & Q(categories__isnull=True)))
        .order_by("-discount_percent").first()
    )


# --- Affiliates -------------------------------------------------------------
def affiliate_from_request(request):
    data = request.session.get(AFFILIATE_SESSION_KEY) if hasattr(request, "session") else None
    if not data:
        return None
    days = MarketplaceSettings.get().affiliate_cookie_days
    if timezone.now().timestamp() - data.get("ts", 0) > days * 86400:
        return None
    aff = Affiliate.objects.filter(code=data.get("code"), status="approved").first()
    if aff and request.user.is_authenticated and aff.user_id == request.user.pk:
        return None  # self-referral
    return aff


def record_affiliate_commission(order):
    from apps.finance.services import post_affiliate_commission

    aff = order.affiliate
    if not aff or AffiliateCommission.objects.filter(order=order).exists():
        return
    rate = aff.commission_rate if aff.commission_rate is not None else MarketplaceSettings.get().affiliate_commission_rate
    # Paid from the marketplace commission, never from vendor earnings.
    commission_pool = sum(i.commission_amount for i in order.items.all())
    amount = money(min(commission_pool, order.total - order.tax_total) * rate / 100)
    flags = []
    if order.email.lower() == aff.user.email.lower():
        flags.append("Buyer email matches affiliate")
    if order.ip_address and aff.clicks.filter(created_at__gte=timezone.now() - timedelta(minutes=1)).count() > 20:
        flags.append("Click flooding")
    if order.fraud_score >= 70:
        flags.append("High order fraud score")
    AffiliateCommission.objects.create(affiliate=aff, order=order, amount=amount, rate=rate, status="pending", fraud_flags=flags)
    if amount and not flags:
        post_affiliate_commission(aff, order, amount)


# --- Subscriptions ----------------------------------------------------------
RENEWABLE_GATEWAYS = {"stripe", "mpesa", "paypal", "sandbox"}


def _subscription_amount(sub, gateway_code):
    from apps.core.models import Currency

    currency = "KES" if gateway_code == "mpesa" else "USD"
    cur = Currency.objects.filter(code=currency).first()
    return (cur.from_base(sub.plan.price) if cur else sub.plan.price), currency


def start_subscription_payment(sub, gateway_code, request=None, phone=""):
    """Interactive payment for a subscription period (first purchase or manual renewal)."""
    from apps.payments.gateways import available_gateways, get_gateway
    from apps.payments.gateways.base import GatewayError
    from apps.payments.models import Payment
    from apps.payments.services import apply_result

    if gateway_code not in RENEWABLE_GATEWAYS or gateway_code not in {g.code for g in available_gateways()}:
        raise GatewayError("That payment method isn't available for memberships.")
    amount, currency = _subscription_amount(sub, gateway_code)
    payment = Payment.objects.create(subscription=sub, user=sub.user, gateway=gateway_code, amount=amount, currency=currency, amount_base=sub.plan.price, phone=phone or sub.mpesa_phone)
    gateway = get_gateway(gateway_code)
    try:
        result = gateway.initiate(payment, request, phone=payment.phone, mode="stk_push")
    except GatewayError as e:
        payment.status = Payment.Status.FAILED
        payment.failure_reason = str(e)[:255]
        payment.save(update_fields=["status", "failure_reason"])
        raise
    if result.kind == "complete":
        payment = apply_result(payment, gateway.verify(payment))
    sub.refresh_from_db()
    return payment, result


def activate_subscription(sub, payment=None):
    """Extend the period after a successful payment and remember how to charge next time."""
    from apps.messaging.services import notify

    renewing = sub.current_period_end is not None
    now = timezone.now()
    start = max(sub.current_period_end or now, now)
    sub.current_period_start = start
    sub.current_period_end = start + (timedelta(days=365) if sub.plan.interval == "year" else timedelta(days=30))
    sub.status = Subscription.Status.ACTIVE
    sub.downloads_this_period = 0
    sub.expiry_notified = False
    sub.renewal_attempts = 0
    sub.grace_until = None
    if payment is not None:
        sub.renewal_gateway = payment.gateway
        if payment.gateway == "mpesa" and payment.phone:
            sub.mpesa_phone = payment.phone
        if payment.gateway == "stripe":
            try:
                from apps.payments.gateways import get_gateway

                info = get_gateway("stripe").saved_method_for(payment)
                if info:
                    sub.stripe_customer, sub.stripe_payment_method, sub.card_summary = info
            except Exception:  # noqa: BLE001 - renewal falls back to a manual link
                pass
    sub.save()
    if renewing and payment is not None:
        notify(sub.user, "subscription_renewed", {"subscription": sub}, url="/account/subscriptions/")
    return sub


def charge_renewal(sub):
    """Automatic renewal attempt. Card: off-session charge. M-Pesa: STK prompt to the saved number."""
    from apps.messaging.services import notify
    from apps.payments.gateways import get_gateway
    from apps.payments.gateways.base import GatewayError, VerifyResult
    from apps.payments.models import Payment
    from apps.payments.services import apply_result

    sub.renewal_attempts += 1
    sub.last_renewal_attempt_at = timezone.now()
    sub.save(update_fields=["renewal_attempts", "last_renewal_attempt_at"])
    if not sub.can_auto_charge:
        notify(sub.user, "subscription_renewal_due", {"subscription": sub}, url=f"/membership/renew/{sub.pk}/")
        return None
    gateway_code = sub.renewal_gateway
    amount, currency = _subscription_amount(sub, gateway_code)
    payment = Payment.objects.create(subscription=sub, user=sub.user, gateway=gateway_code, method_detail="auto_renewal", amount=amount, currency=currency, amount_base=sub.plan.price, phone=sub.mpesa_phone)
    gateway = get_gateway(gateway_code)
    try:
        if gateway_code == "stripe":
            result = gateway.charge_saved(payment, sub.stripe_customer, sub.stripe_payment_method)
        elif gateway_code == "mpesa":
            gateway.initiate(payment, None, phone=sub.mpesa_phone, mode="stk_push")
            notify(sub.user, "subscription_renewal_prompt", {"subscription": sub, "payment": payment}, url=f"/payments/status/{payment.reference}/", sms=True)
            return payment  # completes via the M-Pesa callback
        else:
            result = gateway.verify(payment)
    except GatewayError as e:
        result = VerifyResult(status="failed", reason=str(e))
    return apply_result(payment, result)


def handle_renewal_failure(sub, reason=""):
    from apps.messaging.services import notify

    if sub.status == Subscription.Status.ACTIVE and sub.current_period_end and sub.current_period_end <= timezone.now() + timedelta(days=1):
        sub.status = Subscription.Status.PAST_DUE
        sub.grace_until = max(sub.current_period_end, timezone.now()) + timedelta(days=Subscription.GRACE_DAYS)
        sub.save(update_fields=["status", "grace_until"])
    notify(sub.user, "subscription_payment_failed", {"subscription": sub, "reason": reason}, url=f"/membership/renew/{sub.pk}/", sms=True)
