from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.catalog.models import RecentlyViewed, Wishlist
from apps.catalog.search import recommendations_for
from apps.licensing.models import Licence
from apps.licensing.services import deactivate as deactivate_licence


@login_required
def home(request):
    u = request.user
    licences = u.licences.select_related("product", "licence_type").order_by("-created_at")
    updates = [l for l in licences[:50] if l.product.last_updated_at and l.product.last_updated_at > l.created_at]
    return render(request, "dashboard/customer/home.html", {
        "recent_orders": u.orders.all()[:5],
        "licence_count": licences.count(),
        "recent_licences": licences[:6],
        "updates": updates[:6],
        "wishlist_count": u.wishlist.count(),
        "open_tickets": u.tickets.exclude(status__in=["resolved", "closed"]).count(),
        "recently_viewed": RecentlyViewed.objects.filter(user=u).select_related("product")[:6],
        "recommended": recommendations_for(u, 4),
    })


@login_required
def downloads(request):
    licences = request.user.licences.select_related("product", "product__vendor", "licence_type", "order_item__order").order_by("-created_at")
    q = request.GET.get("q", "").strip()
    if q:
        licences = licences.filter(product__title__icontains=q)
    page = Paginator(licences, 20).get_page(request.GET.get("page"))
    rows = []
    for lic in page.object_list:
        version = lic.product.current_version
        files = []
        if version:
            files = [f for f in version.files.all() if f.available_for(lic.licence_type) and f.scan_status != "infected"]
        api = None
        if lic.product.kind == "api":
            used = lic.usage_this_month()
            api = {"used": used, "quota": lic.monthly_quota, "pct": min(100, round(used / lic.monthly_quota * 100)) if lic.monthly_quota else 0}
        rows.append({"licence": lic, "version": version, "files": files, "api": api,
                     "has_update": bool(lic.product.last_updated_at and lic.product.last_updated_at > lic.created_at)})
    return render(request, "dashboard/customer/downloads.html", {"rows": rows, "page": page, "q": q})


@login_required
def licence_detail(request, key):
    lic = get_object_or_404(Licence.objects.select_related("product", "licence_type", "order_item__order"), key=key, customer=request.user)
    if request.method == "POST" and request.POST.get("deactivate"):
        deactivate_licence(str(lic.purchase_code), activation_id=request.POST["deactivate"], actor=request.user)
        messages.success(request, "Activation removed. You can now activate on another domain.")
        return redirect("dashboard:licence", key=key)
    versions = lic.product.versions.filter(status="approved").prefetch_related("files").order_by("-created_at")
    return render(request, "dashboard/customer/licence_detail.html", {
        "licence": lic, "activations": lic.activations.all(), "events": lic.events.all()[:30], "versions": versions,
        "downloads": lic.download_logs.all()[:20],
    })


@login_required
def update_centre(request):
    """Every owned item with versions newer than the one the customer last downloaded."""
    from apps.downloads.models import DownloadLog

    from apps.catalog.compat import vtuple

    rows = []
    for lic in request.user.licences.filter(status="active").select_related("product", "product__vendor", "licence_type"):
        if lic.product.kind == "api":
            continue
        versions = list(lic.product.versions.filter(status="approved").order_by("-created_at"))
        if not versions:
            continue
        last = DownloadLog.objects.filter(licence=lic).order_by("-created_at").values_list("version", flat=True).first()
        if last:
            newer = [v for v in versions if vtuple(v.version) > vtuple(last)]
        else:
            newer = [v for v in versions if v.released_at and v.released_at > lic.created_at]
        rows.append({"licence": lic, "latest": versions[0], "installed": last, "newer": newer,
                     "security": any(v.release_type == "security" or v.is_urgent for v in newer)})
    rows.sort(key=lambda r: (not r["security"], not r["newer"], r["licence"].product.title))
    return render(request, "dashboard/customer/updates.html", {"rows": rows, "pending": sum(1 for r in rows if r["newer"])})


@login_required
def orders(request):
    page = Paginator(request.user.orders.prefetch_related("items"), 20).get_page(request.GET.get("page"))
    return render(request, "dashboard/customer/orders.html", {"page": page})


@login_required
def wishlist(request):
    return render(request, "dashboard/customer/wishlist.html", {"items": Wishlist.objects.filter(user=request.user).select_related("product", "product__vendor")})


@login_required
def subscriptions(request):
    return render(request, "dashboard/customer/subscriptions.html", {"subscriptions": request.user.subscriptions.select_related("plan")})


@login_required
@require_POST
def dismiss_recent(request):
    RecentlyViewed.objects.filter(user=request.user).delete()
    return redirect("dashboard:home")
