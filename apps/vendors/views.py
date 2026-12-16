from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core.models import MarketplaceSettings
from apps.core.utils import audit

from .forms import VendorApplicationForm, VendorDocumentForm
from .models import VendorFollow, VendorProfile


def storefront(request, slug):
    vendor = get_object_or_404(VendorProfile, slug=slug)
    if vendor.status != "approved" and not request.user.is_staff:
        return render(request, "vendors/unavailable.html", {"vendor": vendor}, status=404)
    products = Product.objects.published().filter(vendor=vendor)
    sort = request.GET.get("sort", "popular")
    products = products.order_by({"newest": "-published_at", "rating": "-rating_avg", "price": "price"}.get(sort, "-sales_count"))
    page = Paginator(products, 24).get_page(request.GET.get("page"))
    from apps.reviews.models import Review

    return render(request, "vendors/storefront.html", {
        "vendor": vendor,
        "stats": vendor.stats(),
        "page": page,
        "sort": sort,
        "following": request.user.is_authenticated and VendorFollow.objects.filter(user=request.user, vendor=vendor).exists(),
        "recent_reviews": Review.objects.filter(product__vendor=vendor, status="published").select_related("product", "user")[:6],
        "featured": [p for p in vendor.featured_products.all() if p.status == "published"][:6],
        "bundles": [b for b in vendor.bundles.filter(is_active=True) if b.is_live and len(b.items()) >= 2],
        "reputation": getattr(vendor, "reputation", None),
    })


@login_required
@require_POST
def follow(request, slug):
    vendor = get_object_or_404(VendorProfile, slug=slug)
    obj, created = VendorFollow.objects.get_or_create(user=request.user, vendor=vendor)
    if not created:
        obj.delete()
    return redirect(vendor)


@login_required
def apply(request):
    existing = getattr(request.user, "vendor_profile", None)
    if existing and existing.status in ("approved",):
        return redirect("dashboard:vendor_home")
    form = VendorApplicationForm(request.POST or None, request.FILES or None, instance=existing, initial={"contact_email": request.user.email, "country": request.user.country or "KE"})
    doc_form = VendorDocumentForm(request.POST or None, request.FILES or None, prefix="doc")
    if request.method == "POST" and form.is_valid():
        vp = form.save(commit=False)
        vp.user = request.user
        vp.agreement_accepted_at = timezone.now()
        auto = not MarketplaceSettings.get().require_vendor_verification
        vp.status = VendorProfile.Status.APPROVED if auto else VendorProfile.Status.PENDING
        vp.save()
        if request.FILES.get("doc-file") and doc_form.is_valid():
            d = doc_form.save(commit=False)
            d.vendor = vp
            d.save()
        audit("vendor.applied", request=request, target=vp)
        messages.success(request, "Application received! We'll review it within 1–2 business days." if not auto else "Your store is live - start uploading products.")
        return redirect("dashboard:vendor_home")
    return render(request, "vendors/apply.html", {"form": form, "doc_form": doc_form, "existing": existing})
