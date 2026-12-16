from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.forms import StyledFormMixin
from apps.catalog.models import Product
from apps.core.models import MarketplaceSettings
from apps.licensing.models import LicenceType
from apps.marketing.models import Coupon
from apps.payments.gateways import available_gateways

from .cart import add_to_cart, get_cart, summarise
from .models import CartItem, Order
from .services import CheckoutError, create_order_from_cart


def cart_view(request):
    cart = get_cart(request, create=False)
    country = request.session.get("country", "")
    summary = summarise(cart, country, request.session.get("currency")) if cart else None
    return render(request, "orders/cart.html", {"cart": cart, "summary": summary})


@require_POST
def cart_add(request, slug):
    product = get_object_or_404(Product, slug=slug)
    if not product.is_purchasable:
        messages.error(request, "This item is not available for purchase.")
        return redirect(product)
    lt = LicenceType.objects.filter(pk=request.POST.get("licence_type"), is_active=True).first() or LicenceType.objects.filter(is_default=True).first()
    qty = max(1, min(int(request.POST.get("quantity", 1) or 1), 50))
    add_to_cart(get_cart(request), product, lt, qty, extend_support=bool(request.POST.get("extend_support")))
    if request.POST.get("buy_now"):
        return redirect("orders:checkout")
    messages.success(request, f"Added “{product.title}” ({lt.name}) to your cart.")
    return redirect("orders:cart")


@require_POST
def renew_support(request, key):
    """Add a support renewal for one of the user's licences to the cart."""
    from django.contrib.auth.views import redirect_to_login

    from apps.licensing.models import Licence

    from .cart import SupportRenewalError, add_support_renewal

    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    lic = get_object_or_404(Licence.objects.select_related("product", "licence_type", "order_item"), key=key, customer=request.user)
    try:
        add_support_renewal(get_cart(request), lic)
    except SupportRenewalError as e:
        messages.error(request, str(e))
        return redirect("dashboard:downloads")
    messages.success(request, f"Support renewal for “{lic.product.title}” added - {lic.product.support_extension_months} more months.")
    return redirect("orders:checkout" if request.POST.get("buy_now") else "orders:cart")


@require_POST
def cart_add_bundle(request, slug):
    from apps.catalog.models import Bundle

    from .cart import add_bundle_to_cart

    bundle = get_object_or_404(Bundle, slug=slug, is_active=True)
    if not bundle.is_live or len(bundle.items()) < 2:
        messages.error(request, "This bundle is no longer available.")
        return redirect(bundle.vendor)
    pricing = add_bundle_to_cart(get_cart(request), bundle)
    messages.success(request, f"Added “{bundle.title}” - you save ${pricing['savings']}.")
    return redirect("orders:checkout" if request.POST.get("buy_now") else "orders:cart")


@require_POST
def cart_update(request, item_id):
    cart = get_cart(request, create=False)
    item = get_object_or_404(CartItem, pk=item_id, cart=cart)
    action = request.POST.get("action")
    if action == "remove":
        item.delete()
        messages.info(request, "Item removed.")
    else:
        qty = max(1, min(int(request.POST.get("quantity", 1) or 1), 50))
        lt = LicenceType.objects.filter(pk=request.POST.get("licence_type"), is_active=True).first()
        if item.bundle_id and (qty != item.quantity or (lt and lt != item.licence_type)):
            item.bundle, item.price_override = None, None  # changing a bundled item removes the bundle price
            messages.info(request, "That item was removed from its bundle price because its licence or seats changed.")
        if item.is_support_renewal:
            return redirect("orders:cart")  # renewals cover the licence's seats; nothing to change
        if request.POST.get("support") is not None:
            item.support_months = item.product.support_extension_months if request.POST.get("support") == "1" and item.product.offers_support_extension else 0
        item.quantity = qty
        if lt and not CartItem.objects.filter(cart=cart, product=item.product, licence_type=lt).exclude(pk=item.pk).exists():
            item.licence_type = lt
        item.save()
    return redirect("orders:cart")


@require_POST
def apply_coupon(request):
    cart = get_cart(request)
    code = (request.POST.get("code") or "").strip().upper()
    if request.POST.get("remove"):
        cart.coupon = None
        cart.save(update_fields=["coupon"])
        return redirect(request.POST.get("next") or "orders:cart")
    coupon = Coupon.objects.filter(code=code).first()
    if not coupon:
        messages.error(request, "That code isn't valid.")
    else:
        from apps.marketing.services import validate_coupon

        ok, err = validate_coupon(coupon, request.user, list(cart.items.select_related("product")))
        if ok:
            cart.coupon = coupon
            cart.save(update_fields=["coupon"])
            messages.success(request, f"Code {coupon.code} applied.")
        else:
            messages.error(request, err)
    return redirect(request.POST.get("next") or "orders:cart")


class CheckoutForm(StyledFormMixin, forms.Form):
    email = forms.EmailField()
    billing_name = forms.CharField(max_length=150, label="Full name")
    billing_company = forms.CharField(max_length=150, required=False, label="Company (optional)")
    billing_tax_id = forms.CharField(max_length=64, required=False, label="VAT / KRA PIN (optional)")
    country = forms.ChoiceField(choices=[("KE", "Kenya"), ("UG", "Uganda"), ("TZ", "Tanzania"), ("RW", "Rwanda"), ("NG", "Nigeria"), ("ZA", "South Africa"), ("GB", "United Kingdom"), ("US", "United States"), ("DE", "Germany"), ("FR", "France"), ("IN", "India"), ("OTHER", "Other")])
    currency = forms.ChoiceField(choices=[])
    gateway = forms.ChoiceField(choices=[], widget=forms.RadioSelect)
    phone = forms.CharField(max_length=20, required=False, label="M-Pesa phone number", help_text="e.g. 0712 345 678")
    mpesa_mode = forms.ChoiceField(choices=[("stk_push", "STK push to my phone"), ("paybill", "Pay via Paybill"), ("till", "Pay via Till number")], required=False, initial="stk_push", widget=forms.RadioSelect)
    accept_terms = forms.BooleanField(label="I agree to the Terms of Service and the licence terms for each item")

    def __init__(self, *args, gateways=(), currencies=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gateway"].choices = [(g.code, g.name) for g in gateways]
        self.fields["currency"].choices = [(c.code, f"{c.code} - {c.name}") for c in currencies]
        self.fields["gateway"].widget.attrs["class"] = "peer sr-only"

    def clean(self):
        data = super().clean()
        if data.get("gateway") == "mpesa" and data.get("mpesa_mode", "stk_push") in ("", "stk_push") and not data.get("phone"):
            self.add_error("phone", "Enter the M-Pesa number to receive the payment prompt.")
        return data


def checkout(request):
    from apps.core.models import Currency

    cart = get_cart(request, create=False)
    if not cart or not cart.items.exists():
        messages.info(request, "Your cart is empty.")
        return redirect("orders:cart")
    settings_obj = MarketplaceSettings.get()
    if not request.user.is_authenticated and not settings_obj.allow_guest_checkout:
        return redirect(f"/accounts/login/?next={request.path}")
    gateways = available_gateways()
    currencies = Currency.objects.filter(is_active=True)
    initial = {
        "email": request.user.email if request.user.is_authenticated else cart.email,
        "billing_name": request.user.get_full_name() if request.user.is_authenticated else "",
        "country": request.session.get("country") or (request.user.country if request.user.is_authenticated else "") or "KE",
        "currency": request.session.get("currency", "USD"),
        "phone": request.user.phone if request.user.is_authenticated and request.user.phone else "",
        "gateway": gateways[0].code if gateways else "",
        "mpesa_mode": "stk_push",
    }
    form = CheckoutForm(request.POST or None, initial=initial, gateways=gateways, currencies=currencies)
    country = (request.POST.get("country") or initial["country"]).replace("OTHER", "")
    currency = request.POST.get("currency") or initial["currency"]
    summary = summarise(cart, country, currency)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        cart.email = d["email"]
        cart.save(update_fields=["email"])
        request.session["country"] = d["country"]
        request.session["currency"] = d["currency"]
        try:
            order = create_order_from_cart(
                request, cart, email=d["email"], phone=d.get("phone", ""), country=d["country"].replace("OTHER", ""),
                currency=d["currency"], billing_name=d["billing_name"], billing_company=d.get("billing_company", ""), billing_tax_id=d.get("billing_tax_id", ""),
            )
        except CheckoutError as e:
            messages.error(request, str(e))
            return redirect("orders:cart")
        request.session.setdefault("guest_orders", [])
        request.session["guest_orders"] = [*request.session["guest_orders"], order.number][-20:]
        request.session["pay_args"] = {"phone": d.get("phone", ""), "mode": d.get("mpesa_mode") or "stk_push"}
        return redirect("payments:start", number=order.number, gateway=d["gateway"])
    return render(request, "orders/checkout.html", {"form": form, "summary": summary, "cart": cart, "gateways": gateways})


def _can_view(request, order):
    if request.user.is_authenticated and (order.user_id == request.user.pk or request.user.is_staff):
        return True
    return order.number in request.session.get("guest_orders", [])


def order_detail(request, number):
    order = get_object_or_404(Order.objects.prefetch_related("items__product", "items__licence_type", "payments"), number=number)
    if not _can_view(request, order):
        raise Http404
    return render(request, "orders/order_detail.html", {"order": order})


def invoice(request, number):
    order = get_object_or_404(Order, number=number)
    if not _can_view(request, order) or not order.is_paid:
        raise Http404
    return render(request, "orders/invoice.html", {"order": order, "settings": MarketplaceSettings.get(), "payment": order.payments.filter(status__in=["succeeded", "partially_refunded", "refunded"]).first()})
