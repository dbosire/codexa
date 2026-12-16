import csv
import os
import secrets
from datetime import date, timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files import File
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product, ProductFile, ProductMedia, ProductStat, ProductVersion, UploadSession
from apps.catalog.tasks import generate_thumbnail, scan_file
from apps.core.models import MarketplaceSettings
from apps.core.utils import audit, sha256_file
from apps.finance import services as finance
from apps.marketing.models import Coupon
from apps.messaging.models import Announcement
from apps.orders.models import OrderItem
from apps.reviews.models import Review
from apps.vendors.forms import PayoutSettingsForm, StorefrontForm, VendorDocumentForm
from apps.vendors.reputation import refresh as refresh_reputation

from .forms import LicenceOptionsForm, ProductForm, VendorCouponForm, VersionForm


def vendor_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        vp = getattr(request.user, "vendor_profile", None)
        if vp is None:
            return redirect("vendors:apply")
        if vp.status != "approved" and view.__name__ not in ("vendor_home", "storefront_settings", "documents"):
            messages.info(request, "Your vendor application is still under review.")
            return redirect("dashboard:vendor_home")
        request.vendor = vp
        return view(request, *args, **kwargs)

    return wrapper


@vendor_required
def vendor_home(request):
    v = request.vendor
    since = timezone.now() - timedelta(days=30)
    items = OrderItem.objects.filter(vendor=v, order__status__in=["paid", "partially_refunded"])
    recent = items.filter(order__paid_at__gte=since)
    daily = (
        recent.annotate(day=TruncDate("order__paid_at")).values("day").annotate(sales=Count("id"), revenue=Sum("vendor_earning")).order_by("day")
    )
    stats = ProductStat.objects.filter(product__vendor=v, date__gte=since.date()).aggregate(views=Sum("views"), sales=Sum("sales"), downloads=Sum("downloads"), carts=Sum("add_to_cart"))
    views_ = stats["views"] or 0
    return render(request, "dashboard/vendor/home.html", {
        "vendor": v,
        "balances": finance.vendor_balances(v),
        "sales_30": recent.count(),
        "revenue_30": recent.aggregate(t=Sum("net_amount"))["t"] or 0,
        "earnings_30": recent.aggregate(t=Sum("vendor_earning"))["t"] or 0,
        "commission_30": recent.aggregate(t=Sum("commission_amount"))["t"] or 0,
        "views_30": views_,
        "downloads_30": stats["downloads"] or 0,
        "conversion": round((stats["sales"] or 0) / views_ * 100, 2) if views_ else 0,
        "chart": [{"day": d["day"].isoformat(), "sales": d["sales"], "revenue": float(d["revenue"] or 0)} for d in daily],
        "top_products": Product.objects.filter(vendor=v).order_by("-sales_count")[:5],
        "pending_products": Product.objects.filter(vendor=v, status__in=["pending", "changes_requested"]).count(),
        "recent_sales": items.select_related("order", "licence_type").order_by("-created_at")[:8],
        "recent_reviews": Review.objects.filter(product__vendor=v, status="published").select_related("product", "user")[:5],
        "open_tickets": v.tickets.exclude(status__in=["resolved", "closed"]).count(),
        "reputation": getattr(v, "reputation", None) or refresh_reputation(v),
        "rep_labels": [("rating", "Ratings"), ("support", "Support speed"), ("satisfaction", "Satisfaction"), ("sales", "Sales"), ("maintenance", "Updates"), ("trust", "Trust")],
        "announcements": Announcement.objects.filter(is_published=True, audience__in=["all", "vendors"])[:3],
    })


@vendor_required
def products(request):
    qs = Product.objects.filter(vendor=request.vendor).select_related("primary_category").order_by("-updated_at")
    if status := request.GET.get("status"):
        qs = qs.filter(status=status)
    return render(request, "dashboard/vendor/products.html", {"page": Paginator(qs, 20).get_page(request.GET.get("page")), "statuses": Product.Status.choices, "status": status})


@vendor_required
def product_edit(request, pk=None):
    product = get_object_or_404(Product, pk=pk, vendor=request.vendor) if pk else None
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False)
        p.vendor = request.vendor
        creating = p.pk is None
        if p.status == Product.Status.PUBLISHED and not creating and form.has_changed():
            p.last_updated_at = timezone.now()
        new_card = "thumbnail" in form.changed_data and bool(p.thumbnail) and not getattr(p.thumbnail, "_committed", True)
        if new_card:
            # Vendor's own card image: crop to 3:2, re-encode, and stop using the default artwork.
            from apps.catalog.tasks import card_image_from_upload

            p.thumbnail.save(f"{p.slug}-card.webp", card_image_from_upload(p.thumbnail.file), save=False)
            p.cover_is_generated = False
        p.save()
        form.save_m2m()
        form.save_m2m_extra(p)
        for i, img in enumerate(request.FILES.getlist("screenshots")[:20]):
            ProductMedia.objects.create(product=p, image=img, order=p.media.count() + i)
        renamed = bool({"title", "primary_category"} & set(form.changed_data))
        if not p.thumbnail or (p.cover_is_generated and renamed):
            generate_thumbnail.delay(p.pk, force=True)
        audit("product.created" if creating else "product.edited", request=request, target=p)
        messages.success(request, "Saved. Next: upload your files." if creating else "Changes saved.")
        return redirect("dashboard:vendor_version_new", pk=p.pk) if creating else redirect("dashboard:vendor_product_edit", pk=p.pk)
    from apps.ai.client import is_available as ai_available
    from apps.catalog.compat import TECHNOLOGIES

    from apps.catalog.models import Category

    ctx = {"form": form, "product": product, "ai_available": ai_available(),
           "category_types": {str(c.pk): c.effective_item_type() for c in Category.objects.filter(is_active=True).select_related("parent")}}
    if product:
        from apps.ai.models import CodeReport

        reports = {r.product_file_id: r for r in CodeReport.objects.filter(product_file__version__product=product)}
        ctx.update({
            "compat_rows": product.compatibility.all(),
            "technologies": TECHNOLOGIES,
            "translations": {t.language: t for t in product.translations.all()},
            "other_languages": [(code, name) for code, name in settings.LANGUAGES if code != "en"],
            "reports": reports,
            "sandbox": getattr(product, "sandbox", None),
            "versions": product.versions.prefetch_related("files"),
            "media": product.media.all(),
            "reviews_history": product.submission_reviews.select_related("reviewer")[:10],
            "licence_form": LicenceOptionsForm(product=product),
            "checklist": submission_checklist(product),
        })
    ctx["marketplace"] = MarketplaceSettings.get()
    return render(request, "dashboard/vendor/product_form.html", ctx)


def submission_checklist(product):
    cat = product.primary_category
    v = product.versions.order_by("-created_at").first()
    return [
        ("Title, description & category", bool(product.title and product.description and cat)),
        ("Thumbnail / preview image", bool(product.thumbnail or product.preview_image)),
        (f"At least {cat.min_screenshots} screenshot(s)", product.media.count() >= cat.min_screenshots),
        ("Live demo URL", bool(product.demo_url) or not cat.requires_live_demo),
        ("Documentation", bool(product.documentation_url or product.installation_instructions) or not cat.requires_documentation),
        ("Main file uploaded", bool(v and v.files.filter(kind="main").exists())),
        ("Price & licences configured", product.is_free or product.price > 0),
    ]


@vendor_required
@require_POST
def product_submit(request, pk):
    p = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    missing = [label for label, ok in submission_checklist(p) if not ok]
    if missing:
        messages.error(request, "Complete these before submitting: " + "; ".join(missing))
    elif p.status in ("draft", "changes_requested", "rejected"):
        p.status = Product.Status.PENDING
        p.save(update_fields=["status"])
        audit("product.submitted", request=request, target=p)
        messages.success(request, "Submitted for review. Typical review time is 2–5 business days.")
    return redirect("dashboard:vendor_product_edit", pk=pk)


@vendor_required
@require_POST
def product_toggle_sales(request, pk):
    p = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    p.sales_enabled = not p.sales_enabled
    p.save(update_fields=["sales_enabled"])
    audit("product.sales_toggled", request=request, target=p, enabled=p.sales_enabled)
    messages.success(request, f"Sales {'enabled' if p.sales_enabled else 'paused'} for {p.title}.")
    return redirect(request.META.get("HTTP_REFERER") or "dashboard:vendor_products")


@vendor_required
@require_POST
def product_archive(request, pk):
    p = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    p.status = Product.Status.ARCHIVED
    p.save(update_fields=["status"])
    messages.info(request, "Item archived. Existing buyers keep their downloads.")
    return redirect("dashboard:vendor_products")


@vendor_required
@require_POST
def media_delete(request, pk, media_id):
    ProductMedia.objects.filter(pk=media_id, product__pk=pk, product__vendor=request.vendor).delete()
    return redirect("dashboard:vendor_product_edit", pk=pk)


@vendor_required
@require_POST
def compatibility(request, pk):
    """Save the author's declared compatibility (overrides auto-detected rows)."""
    from apps.catalog.compat import TECH_LABELS, satisfies
    from apps.catalog.models import ProductCompatibility

    p = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    techs = request.POST.getlist("technology")
    constraints = request.POST.getlist("constraint")
    tested = request.POST.getlist("tested_up_to")
    keep = set()
    for t, c, tu in zip(techs, constraints, tested):
        t, c, tu = t.strip(), c.strip()[:60], tu.strip()[:20]
        if t not in TECH_LABELS:
            continue
        try:
            satisfies("1.0", c)  # validates the syntax
        except (ValueError, IndexError):
            messages.error(request, f"Couldn't understand the {TECH_LABELS[t]} constraint “{c}”.")
            continue
        ProductCompatibility.objects.update_or_create(product=p, technology=t, defaults={"constraint": c, "tested_up_to": tu, "source": "vendor", "detected_from": ""})
        keep.add(t)
    ProductCompatibility.objects.filter(product=p).exclude(technology__in=keep).delete()
    messages.success(request, "Compatibility saved. Buyers can now check their versions on your item page.")
    return redirect(f"/vendor/products/{pk}/#compatibility")


@vendor_required
def bundles(request):
    from apps.catalog.models import Bundle

    return render(request, "dashboard/vendor/bundles.html", {"bundles": Bundle.objects.filter(vendor=request.vendor).prefetch_related("products")})


@vendor_required
def bundle_edit(request, pk=None):
    from apps.catalog.models import Bundle

    from .forms import BundleForm

    bundle = get_object_or_404(Bundle, pk=pk, vendor=request.vendor) if pk else None
    form = BundleForm(request.POST or None, instance=bundle, vendor=request.vendor)
    if request.method == "POST":
        if bundle and request.POST.get("delete"):
            bundle.delete()
            messages.info(request, "Bundle deleted.")
            return redirect("dashboard:vendor_bundles")
        if form.is_valid():
            b = form.save(commit=False)
            b.vendor = request.vendor
            b.save()
            form.save_m2m()
            messages.success(request, f"Bundle saved - {b.pricing()['price']} USD for {len(b.items())} items.")
            return redirect("dashboard:vendor_bundles")
    return render(request, "dashboard/vendor/bundle_form.html", {"form": form, "bundle": bundle, "pricing": bundle.pricing() if bundle else None})


@vendor_required
@require_POST
def licence_options(request, pk):
    p = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    form = LicenceOptionsForm(request.POST, product=p)
    if form.is_valid():
        form.save()
        messages.success(request, "Licence pricing saved.")
    return redirect("dashboard:vendor_product_edit", pk=pk)


def _attach_file(version, kind, django_file, name):
    pf = ProductFile(version=version, kind=kind, original_name=name[:255], size=django_file.size)
    pf.sha256 = sha256_file(django_file)
    pf.file.save(name, django_file, save=False)
    pf.save()
    scan_file.delay(pf.pk)
    if kind in ("main", "source", "installer"):
        from apps.ai.tasks import review_package

        review_package.delay(pf.pk)
    return pf


@vendor_required
def version_new(request, pk):
    p = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    first = not p.versions.exists()
    form = VersionForm(request.POST or None, request.FILES or None, product=p, initial={"release_type": "initial" if first else "minor", "version": "1.0.0" if first else ""})
    if request.method == "POST" and form.is_valid():
        v = form.save(commit=False)
        v.product = p
        v.status = ProductVersion.Status.PENDING
        v.save()
        if f := form.cleaned_data.get("main_file"):
            _attach_file(v, "main", f, f.name)
        elif token := form.cleaned_data.get("upload_token"):
            us = UploadSession.objects.filter(uid=token, user=request.user, completed=True).first()
            if us:
                with open(us.temp_path, "rb") as fh:
                    _attach_file(v, "main", File(fh, name=us.filename), us.filename)
                os.remove(us.temp_path)
        if d := form.cleaned_data.get("docs_file"):
            _attach_file(v, "documentation", d, d.name)
        if request.POST.get("auto_docs", "on") == "on":
            from apps.ai.tasks import generate_version_docs

            generate_version_docs.delay(v.pk, request.user.pk)
        if p.status == Product.Status.PUBLISHED:
            # Updates to live items go through a lighter version review.
            messages.success(request, f"Version {v.version} submitted for review. Buyers are notified once approved.")
        else:
            messages.success(request, f"Version {v.version} uploaded. Submit the item for review when ready.")
        audit("version.uploaded", request=request, target=v)
        return redirect("dashboard:vendor_product_edit", pk=pk)
    return render(request, "dashboard/vendor/version_form.html", {"form": form, "product": p, "allowed": p.primary_category.allowed_extension_list(), "chunk": settings.UPLOAD_CHUNK_SIZE})


@vendor_required
@require_POST
def chunk_upload(request):
    """Resumable chunked upload. Client sends: uid (optional), filename, total, offset + chunk."""
    uid = request.POST.get("uid") or secrets.token_hex(16)
    total = int(request.POST.get("total", 0))
    offset = int(request.POST.get("offset", 0))
    filename = os.path.basename(request.POST.get("filename", "upload.zip"))[:200]
    if total > settings.MAX_PRODUCT_FILE_SIZE:
        return JsonResponse({"error": "File too large"}, status=413)
    us = UploadSession.objects.filter(uid=uid, user=request.user).first()
    if not us:
        tmp_dir = settings.PROTECTED_MEDIA_ROOT / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        us = UploadSession.objects.create(uid=uid, user=request.user, filename=filename, total_size=total, temp_path=str(tmp_dir / f"{uid}.part"))
    if request.method == "POST" and "chunk" not in request.FILES:
        return JsonResponse({"uid": us.uid, "received": us.received})  # resume probe
    if offset != us.received:
        return JsonResponse({"uid": us.uid, "received": us.received, "error": "offset_mismatch"}, status=409)
    chunk = request.FILES["chunk"]
    with open(us.temp_path, "ab") as fh:
        for part in chunk.chunks():
            fh.write(part)
    us.received += chunk.size
    us.completed = us.received >= us.total_size
    us.save(update_fields=["received", "completed"])
    return JsonResponse({"uid": us.uid, "received": us.received, "completed": us.completed})


@vendor_required
def sales(request):
    qs = OrderItem.objects.filter(vendor=request.vendor).exclude(order__status__in=["pending", "failed", "cancelled"]).select_related("order", "licence_type", "product").order_by("-created_at")
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="codexa-sales.csv"'
        w = csv.writer(resp)
        w.writerow(["Date", "Order", "Item", "Licence", "Qty", "Net price", "Commission %", "Commission", "Your earning", "Refunded", "Status", "Country"])
        for i in qs:
            w.writerow([i.order.paid_at, i.order.number, i.product_title, i.licence_type.name, i.quantity, i.net_amount, i.commission_rate, i.commission_amount, i.vendor_earning, i.refunded_amount, i.status, i.order.country])
        return resp
    return render(request, "dashboard/vendor/sales.html", {"page": Paginator(qs, 30).get_page(request.GET.get("page"))})


@vendor_required
def earnings(request):
    v = request.vendor
    if request.method == "POST":
        try:
            w = finance.request_withdrawal(v)
            audit("withdrawal.requested", request=request, target=w)
            messages.success(request, f"Withdrawal {w.reference} for ${w.amount} requested.")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("dashboard:vendor_earnings")
    return _earnings_page(request, PayoutSettingsForm(instance=v))


def _earnings_page(request, payout_form):
    v = request.vendor
    s = MarketplaceSettings.get()
    balances = finance.vendor_balances(v)
    return render(request, "dashboard/vendor/earnings.html", {
        "balances": balances,
        "withdrawals": v.withdrawals.all()[:20],
        "earnings": v.earnings.select_related("order_item")[:30],
        "settings": s,
        "payout_form": payout_form,
        "payout_problem": v.payout_problem(),
        "payout_method": v.payout_method_obj(),
        "quote": finance.payout_quote(v, balances["available"]) if balances["available"] else None,
        "vendor_share": s.vendor_share,
    })

@vendor_required
def statement(request):
    today = date.today()
    start = date.fromisoformat(request.GET.get("start") or today.replace(day=1).isoformat())
    end = date.fromisoformat(request.GET.get("end") or today.isoformat())
    data = finance.vendor_statement(request.vendor, start, end)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="statement-{start}-{end}.csv"'
        w = csv.writer(resp)
        w.writerow(["Codexa earnings statement", request.vendor.store_name, start, end])
        w.writerow(["Date", "Order", "Item", "Net sale", "Commission", "Earning", "Refunded"])
        for i in data["items"]:
            w.writerow([i.order.paid_at.date(), i.order.number, i.product_title, i.net_amount, i.commission_amount, i.vendor_earning, i.refunded_amount])
        w.writerow([])
        w.writerow(["Totals", "", "", data["totals"]["gross"], data["totals"]["commission"], data["totals"]["net"], data["totals"]["refunded"]])
        return resp
    return render(request, "dashboard/vendor/statement.html", {**data, "vendor": request.vendor})


@vendor_required
def payout_settings(request):
    form = PayoutSettingsForm(request.POST or None, instance=request.vendor)
    if request.method != "POST":
        return redirect("dashboard:vendor_earnings")
    if form.is_valid():
        form.save()
        audit("vendor.payout_settings_changed", request=request, target=request.vendor)
        messages.success(request, "Payout preferences saved.")
        return redirect("dashboard:vendor_earnings")
    messages.error(request, "Please fix the payout details below.")
    return _earnings_page(request, form)


@vendor_required
def storefront_settings(request):
    form = StorefrontForm(request.POST or None, request.FILES or None, instance=request.vendor)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Storefront updated.")
        return redirect("dashboard:vendor_storefront")
    return render(request, "dashboard/vendor/storefront.html", {"form": form, "doc_form": VendorDocumentForm(), "documents": request.vendor.documents.all()})


@vendor_required
@require_POST
def documents(request):
    form = VendorDocumentForm(request.POST, request.FILES)
    if form.is_valid():
        d = form.save(commit=False)
        d.vendor = request.vendor
        d.save()
        messages.success(request, "Document uploaded for verification.")
    else:
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("dashboard:vendor_storefront")


@vendor_required
def reviews(request):
    qs = Review.objects.filter(product__vendor=request.vendor, status="published").select_related("product", "user", "reply")
    return render(request, "dashboard/vendor/reviews.html", {"page": Paginator(qs, 20).get_page(request.GET.get("page"))})


@vendor_required
def coupons(request):
    if not MarketplaceSettings.get().vendor_coupons_enabled:
        messages.info(request, "Vendor coupons are currently disabled by the marketplace.")
        return redirect("dashboard:vendor_home")
    form = VendorCouponForm(request.POST or None, vendor=request.vendor)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        c.vendor = request.vendor
        c.scope = Coupon.Scope.PRODUCT if form.cleaned_data.get("products") else Coupon.Scope.VENDOR
        c.created_by = request.user
        c.save()
        form.save_m2m()
        messages.success(request, f"Coupon {c.code} created.")
        return redirect("dashboard:vendor_coupons")
    return render(request, "dashboard/vendor/coupons.html", {"form": form, "coupons": Coupon.objects.filter(vendor=request.vendor).annotate(n=Count("redemptions"))})


@vendor_required
def analytics(request):
    days = int(request.GET.get("days", 30))
    since = timezone.localdate() - timedelta(days=days)
    rows = ProductStat.objects.filter(product__vendor=request.vendor, date__gte=since)
    by_day = rows.values("date").annotate(views=Sum("views"), sales=Sum("sales"), downloads=Sum("downloads"), revenue=Sum("revenue")).order_by("date")
    by_product = rows.values("product__title").annotate(views=Sum("views"), impressions=Sum("impressions"), carts=Sum("add_to_cart"), sales=Sum("sales"), revenue=Sum("revenue")).order_by("-revenue")
    items = OrderItem.objects.filter(vendor=request.vendor, order__status="paid", order__paid_at__date__gte=since)
    by_country = items.values("order__country").annotate(n=Count("id"), t=Sum("vendor_earning")).order_by("-t")[:10]
    by_category = items.values("product__primary_category__name").annotate(n=Count("id"), t=Sum("vendor_earning")).order_by("-t")
    return render(request, "dashboard/vendor/analytics.html", {
        "days": days,
        "chart": [{"day": r["date"].isoformat(), "views": r["views"], "sales": r["sales"], "revenue": float(r["revenue"] or 0)} for r in by_day],
        "by_product": [{**r, "ctr": round(r["views"] / r["impressions"] * 100, 1) if r["impressions"] else 0, "conv": round(r["sales"] / r["views"] * 100, 2) if r["views"] else 0} for r in by_product],
        "by_country": by_country,
        "by_category": by_category,
    })
