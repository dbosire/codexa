from decimal import Decimal

from django.conf import settings
from django.db import transaction

from apps.core.models import Currency, TaxRule
from apps.core.utils import money

from .models import Cart, CartItem


def get_cart(request, create=True):
    if not hasattr(request, "session"):
        return None
    if request.user.is_authenticated:
        cart = Cart.objects.filter(user=request.user, is_active=True).order_by("-updated_at").first()
        if cart is None and request.session.session_key:
            # Adopt anonymous cart after login.
            cart = Cart.objects.filter(session_key=request.session.session_key, user__isnull=True, is_active=True).first()
            if cart:
                cart.user = request.user
                cart.save(update_fields=["user"])
        if cart is None and create:
            cart = Cart.objects.create(user=request.user, email=request.user.email)
        return cart
    if not request.session.session_key:
        if not create:
            return None
        request.session.save()
    cart = Cart.objects.filter(session_key=request.session.session_key, user__isnull=True, is_active=True).first()
    if cart is None and create:
        cart = Cart.objects.create(session_key=request.session.session_key)
    return cart


def add_to_cart(cart, product, licence_type, quantity=1, extend_support=False):
    item, created = CartItem.objects.get_or_create(cart=cart, product=product, licence_type=licence_type, renews_licence=None, defaults={"quantity": quantity})
    if not created:
        item.quantity = min(item.quantity + quantity, 50)
    item.support_months = product.support_extension_months if extend_support and product.offers_support_extension else (item.support_months if not created else 0)
    item.save(update_fields=["quantity", "support_months"])
    from apps.catalog.models import ProductStat

    ProductStat.bump(product, "add_to_cart")
    return item


class SupportRenewalError(Exception):
    pass


def add_support_renewal(cart, licence):
    """Put a support renewal for an existing licence in the cart (one per licence)."""
    product = licence.product
    if not product.offers_support_extension:
        raise SupportRenewalError("The author doesn't offer extended support for this item.")
    if licence.status != licence.Status.ACTIVE:
        raise SupportRenewalError("Support can only be renewed for an active licence.")
    clash = CartItem.objects.filter(cart=cart, product=product, licence_type=licence.licence_type).first()
    if clash and clash.renews_licence_id != licence.pk:
        raise SupportRenewalError("Finish or remove the other purchase of this item in your cart first.")
    seats = max(1, licence.order_item.quantity if licence.order_item_id else 1)
    item, _ = CartItem.objects.update_or_create(cart=cart, product=product, licence_type=licence.licence_type,
                                               defaults={"renews_licence": licence, "quantity": seats, "support_months": product.support_extension_months,
                                                         "bundle": None, "price_override": None})
    return item


@transaction.atomic
def add_bundle_to_cart(cart, bundle):
    """Add every bundle item at its allocated (discounted) price; replaces the same items bought singly."""
    pricing = bundle.pricing()
    lt = pricing["licence_type"]
    for p in pricing["items"]:
        CartItem.objects.filter(cart=cart, product=p).delete()
        CartItem.objects.create(cart=cart, product=p, licence_type=lt, quantity=1, bundle=bundle, price_override=pricing["allocated"][p.pk])
    return pricing


def tax_for(country):
    if not country:
        return None
    return TaxRule.objects.filter(country=country.upper(), is_active=True, region="").first()


def summarise(cart, country="", currency_code=None):
    """Compute totals in base currency, then convert for display/charge."""
    from apps.marketing.services import coupon_discount_for_item, validate_coupon

    items = list(cart.items.select_related("product", "product__vendor", "licence_type", "bundle"))
    lines, subtotal, discount = [], Decimal("0"), Decimal("0")
    coupon = cart.coupon
    coupon_error = None
    if coupon:
        ok, coupon_error = validate_coupon(coupon, cart.user, items)
        if not ok:
            coupon = None
    for it in items:
        gross = money(it.line_total)
        d = coupon_discount_for_item(coupon, it, gross) if coupon else Decimal("0")
        d = money(d + campaign_discount(it, gross - d))
        d = min(d, gross)
        lines.append({"item": it, "gross": gross, "discount": d, "net": gross - d, "support": money(it.support_unit_price * it.quantity)})
        subtotal += gross
        discount += d
    rule = tax_for(country)
    net = subtotal - discount
    tax = money(net * rule.rate / 100) if rule and not rule.is_inclusive else Decimal("0")
    total = money(net + tax)
    cur = Currency.objects.filter(code=currency_code or settings.BASE_CURRENCY, is_active=True).first()
    return {
        "lines": lines,
        "subtotal": money(subtotal),
        "discount": money(discount),
        "tax": tax,
        "tax_rule": rule,
        "total": total,
        "coupon": coupon,
        "coupon_error": coupon_error,
        "currency": cur,
        "total_charged": cur.from_base(total) if cur else total,
        "count": len(items),
    }


def campaign_discount(item, amount):
    from apps.marketing.services import active_campaign_for

    if item.in_live_bundle:
        return Decimal("0")  # bundle price is already discounted; campaigns don't stack
    camp = active_campaign_for(item.product)
    if not camp:
        return Decimal("0")
    return money(amount * camp.discount_percent / 100)


@transaction.atomic
def merge_carts(src, dst):
    for it in src.items.all():
        if it.renews_licence_id:
            try:
                add_support_renewal(dst, it.renews_licence)
            except SupportRenewalError:
                pass
            continue
        add_to_cart(dst, it.product, it.licence_type, it.quantity, extend_support=bool(it.support_months))
    src.is_active = False
    src.save(update_fields=["is_active"])
