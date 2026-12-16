"""Order creation and fulfilment.

`fulfil_order` is the single, idempotent entry point called once a payment is verified.
It allocates revenue per vendor, issues licences, posts ledger entries, credits
affiliates and notifies everyone - inside one database transaction.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.core.models import MarketplaceSettings
from apps.core.utils import audit, client_ip, money

from .cart import summarise
from .models import Order, OrderItem


class CheckoutError(Exception):
    pass


@transaction.atomic
def create_order_from_cart(request, cart, *, email, phone="", country="", currency="USD", billing_name="", billing_company="", billing_tax_id=""):
    from apps.marketing.services import affiliate_from_request

    summary = summarise(cart, country, currency)
    if not summary["lines"]:
        raise CheckoutError("Your cart is empty.")
    for line in summary["lines"]:
        if not line["item"].product.is_purchasable and not line["item"].is_support_renewal:
            raise CheckoutError(f"“{line['item'].product.title}” is no longer available.")
    cur = summary["currency"]
    rule = summary["tax_rule"]
    order = Order.objects.create(
        user=request.user if request.user.is_authenticated else None,
        email=email,
        phone=phone,
        country=(country or "").upper(),
        billing_name=billing_name,
        billing_company=billing_company,
        billing_tax_id=billing_tax_id,
        subtotal=summary["subtotal"],
        discount_total=summary["discount"],
        tax_total=summary["tax"],
        total=summary["total"],
        tax_rate=rule.rate if rule else Decimal("0"),
        tax_name=rule.name if rule else "",
        currency=cur.code if cur else "USD",
        exchange_rate=cur.rate_to_base if cur else Decimal("1"),
        total_charged=summary["total_charged"],
        coupon=summary["coupon"],
        affiliate=affiliate_from_request(request),
        terms_accepted_at=timezone.now(),
        terms_version=MarketplaceSettings.get().terms_version,
        ip_address=client_ip(request),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:255],
    )
    from apps.finance.services import resolve_commission_rate

    for line in summary["lines"]:
        it = line["item"]
        net = line["net"]
        tax = money(net * order.tax_rate / 100) if rule and not rule.is_inclusive else Decimal("0")
        rate = resolve_commission_rate(it.product)
        commission = money(net * rate / 100)
        OrderItem.objects.create(
            order=order,
            product=it.product,
            vendor=it.product.vendor,
            licence_type=it.licence_type,
            bundle=it.bundle if it.in_live_bundle else None,
            product_title=it.product.title,
            unit_price=it.unit_price + it.support_unit_price,
            support_months=it.support_months if (it.support_months or it.is_support_renewal) else 0,
            support_amount=line["support"],
            renews_licence=it.renews_licence,
            quantity=it.quantity,
            discount=line["discount"],
            tax=tax,
            net_amount=net,
            commission_rate=rate,
            commission_amount=commission,
            vendor_earning=net - commission,
        )
    from apps.payments.fraud import score_order

    order.fraud_score = score_order(order)
    order.save(update_fields=["fraud_score"])
    audit("order.created", request=request, target=order, total=str(order.total))
    return order


@transaction.atomic
def fulfil_order(order_id, payment=None):
    """Idempotent: safe to call multiple times (webhook retries, duplicate callbacks)."""
    from apps.api.webhooks import emit, sale_payload
    from apps.catalog.models import Product, ProductStat
    from apps.finance.services import post_sale
    from apps.licensing.models import Licence
    from apps.marketing.services import record_affiliate_commission, redeem_coupon
    from apps.messaging.services import notify, notify_email

    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status == Order.Status.PAID:
        return order, False
    if order.status not in (Order.Status.PENDING, Order.Status.FAILED):
        raise CheckoutError(f"Order {order.number} cannot be fulfilled from status {order.status}.")

    order.status = Order.Status.PAID
    order.paid_at = timezone.now()
    order.invoice_number = order.invoice_number or f"INV-{order.number[4:]}"
    order.save(update_fields=["status", "paid_at", "invoice_number", "updated_at"])

    for item in order.items.select_related("product", "licence_type", "vendor__user"):
        item.status = OrderItem.Status.PAID
        item.save(update_fields=["status"])
        if item.is_support_renewal:
            item.renews_licence.extend_support(item.support_months, reason=f"Support renewed - order {order.number}")
            ProductStat.bump(item.product, "revenue", item.net_amount)
            notify(item.vendor.user, "vendor_new_sale", {"item": item, "order": order}, url="/vendor/sales/")
            emit("sale.created", item.vendor.user, sale_payload(item))
            continue
        if not Licence.objects.filter(order_item=item).exists():
            lic = Licence.issue(product=item.product, licence_type=item.licence_type, buyer_email=order.email, customer=order.user, order_item=item,
                                extra_support_months=item.support_months)
            if item.quantity > 1 and lic.max_activations:
                # Multi-seat purchase: one licence key covering N seats.
                lic.max_activations = lic.max_activations * item.quantity
                lic.save(update_fields=["max_activations"])
        Product.objects.filter(pk=item.product_id).update(sales_count=F("sales_count") + item.quantity)
        ProductStat.bump(item.product, "sales", item.quantity)
        ProductStat.bump(item.product, "revenue", item.net_amount)
        notify(item.vendor.user, "vendor_new_sale", {"item": item, "order": order}, url="/vendor/sales/")
        emit("sale.created", item.vendor.user, sale_payload(item))

    from apps.catalog.models import Bundle

    for bundle_id in set(order.items.exclude(bundle=None).values_list("bundle_id", flat=True)):
        Bundle.objects.filter(pk=bundle_id).update(sales_count=F("sales_count") + 1)
    post_sale(order, payment)
    if order.coupon_id:
        redeem_coupon(order)
    if order.affiliate_id:
        record_affiliate_commission(order)
    from apps.orders.models import Cart

    if order.user_id:
        Cart.objects.filter(user=order.user, is_active=True).update(is_active=False)

    if order.user:
        notify(order.user, "order_paid", {"order": order}, url=order.get_absolute_url(), sms=True)
    else:
        notify_email(order.email, "order_paid", {"order": order})
    audit("order.paid", target=order, total=str(order.total))
    return order, True
