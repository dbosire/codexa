import csv
import zipfile
from datetime import date, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.catalog.models import REVIEW_CHECKLIST, Category, Product, ProductFile, ProductVersion, SearchQuery, SubmissionReview
from apps.catalog.tasks import notify_buyers_of_update
from apps.core.models import AuditLog
from apps.core.utils import audit
from apps.finance.models import Withdrawal
from apps.finance.services import account, vendor_balances
from apps.messaging.services import notify
from apps.orders.models import Order, OrderItem
from apps.payments.fraud import FLAG_THRESHOLD, vendor_risk_signals
from apps.payments.models import Payment, Refund
from apps.reviews.models import Review
from apps.support.models import Dispute, Ticket
from apps.vendors.models import VendorProfile


def staff_required(view):
    return staff_member_required(view, login_url="account_login")


def reviewer_required(view):
    @wraps(view)
    @staff_required
    def wrapper(request, *a, **kw):
        if not (request.user.is_superuser or request.user.groups.filter(name__in=["Reviewers", "Moderators"]).exists()):
            messages.error(request, "You need the Reviewers role.")
            return redirect("dashboard:staff_home")
        return view(request, *a, **kw)

    return wrapper


@staff_required
def staff_home(request):
    now = timezone.now()
    since = now - timedelta(days=30)
    paid = Order.objects.filter(status__in=["paid", "partially_refunded"])
    items = OrderItem.objects.filter(order__status__in=["paid", "partially_refunded"])
    payments = Payment.objects.filter(created_at__gte=since)
    daily = paid.filter(paid_at__gte=since).annotate(day=TruncDate("paid_at")).values("day").annotate(n=Count("id"), gmv=Sum("total")).order_by("day")
    vendor_payable = sum(b["available"] + b["pending"] for b in (vendor_balances(v) for v in VendorProfile.objects.filter(status="approved")[:500]))
    return render(request, "dashboard/staff/home.html", {
        "kpi": {
            "users": User.objects.count(),
            "vendors": VendorProfile.objects.filter(status="approved").count(),
            "customers": User.objects.filter(vendor_profile__isnull=True).count(),
            "products": Product.objects.filter(status="published").count(),
            "pending_products": Product.objects.filter(status="pending").count(),
            "pending_versions": ProductVersion.objects.filter(status="pending", product__status="published").count(),
            "pending_vendors": VendorProfile.objects.filter(status="pending").count(),
            "sales": items.aggregate(n=Sum("quantity"))["n"] or 0,
            "gmv": paid.aggregate(t=Sum("total"))["t"] or 0,
            "gmv_30": paid.filter(paid_at__gte=since).aggregate(t=Sum("total"))["t"] or 0,
            "commission": account("4000").balance(),
            "vendor_payable": vendor_payable,
            "pending_withdrawals": Withdrawal.objects.filter(status__in=["requested", "approved"]).count(),
            "pending_withdrawals_total": Withdrawal.objects.filter(status__in=["requested", "approved"]).aggregate(t=Sum("amount"))["t"] or 0,
            "payments_ok": payments.filter(status="succeeded").count(),
            "payments_failed": payments.filter(status__in=["failed", "expired"]).count(),
            "refunds": Refund.objects.filter(created_at__gte=since).count(),
            "refunds_total": Refund.objects.filter(created_at__gte=since).aggregate(t=Sum("amount_base"))["t"] or 0,
            "open_disputes": Dispute.objects.filter(status__in=["open", "vendor_responded", "escalated"]).count(),
            "escalated_tickets": Ticket.objects.filter(status="escalated").count(),
            "new_users_30": User.objects.filter(date_joined__gte=since).count(),
        },
        "chart": [{"day": d["day"].isoformat(), "orders": d["n"], "gmv": float(d["gmv"] or 0)} for d in daily],
        "top_products": Product.objects.filter(status="published").order_by("-sales_count")[:8],
        "top_vendors": items.values("vendor__store_name", "vendor__slug").annotate(t=Sum("net_amount"), n=Count("id")).order_by("-t")[:8],
        "category_perf": items.values("product__primary_category__name").annotate(t=Sum("net_amount"), n=Count("id")).order_by("-t")[:10],
        "fraud_orders": Order.objects.filter(fraud_score__gte=FLAG_THRESHOLD).order_by("-created_at")[:8],
        "suspicious_reviews": Review.objects.filter(suspicion_score__gte=50, status="pending")[:8],
        "infected_files": ProductFile.objects.filter(scan_status__in=["infected", "suspicious"])[:8],
        "gateway_perf": payments.values("gateway").annotate(total=Count("id"), ok=Count("id", filter=Q(status="succeeded"))).order_by("gateway"),
        "top_searches": SearchQuery.objects.filter(created_at__gte=since).values("term").annotate(n=Count("id")).order_by("-n")[:8],
        "zero_searches": SearchQuery.objects.filter(created_at__gte=since, results=0).values("term").annotate(n=Count("id")).order_by("-n")[:8],
    })


@reviewer_required
def review_queue(request):
    teams = request.user.groups.all()
    products = Product.objects.filter(status="pending").select_related("vendor", "primary_category").order_by("updated_at")
    versions = ProductVersion.objects.filter(status="pending", product__status="published").select_related("product", "product__vendor").order_by("created_at")
    if not request.user.is_superuser and request.GET.get("all") != "1":
        # Category review teams: reviewers see their categories (and unassigned ones).
        products = products.filter(Q(primary_category__review_team__in=teams) | Q(primary_category__review_team__isnull=True))
        versions = versions.filter(Q(product__primary_category__review_team__in=teams) | Q(product__primary_category__review_team__isnull=True))
    return render(request, "dashboard/staff/review_queue.html", {"products": products, "versions": versions})


def _zip_listing(pf, limit=400):
    try:
        with pf.file.open("rb") as fh:
            if not zipfile.is_zipfile(fh):
                return None
            fh.seek(0)
            with zipfile.ZipFile(fh) as zf:
                return [{"name": i.filename, "size": i.file_size} for i in zf.infolist()[:limit]]
    except (OSError, zipfile.BadZipFile):
        return None


@reviewer_required
def review_product(request, pk):
    product = get_object_or_404(Product.objects.select_related("vendor", "primary_category"), pk=pk)
    version = product.versions.filter(status="pending").order_by("-created_at").first() or product.versions.order_by("-created_at").first()
    if request.method == "POST":
        decision = request.POST.get("decision")
        checklist = {key: bool(request.POST.get(f"chk_{key}")) for key, _ in REVIEW_CHECKLIST}
        notes = request.POST.get("notes", "").strip()
        if decision not in dict(SubmissionReview.Decision.choices):
            messages.error(request, "Choose a decision.")
            return redirect(request.path)
        if decision == "approved" and not all(checklist.values()):
            messages.error(request, "All checklist items must pass before approval.")
            return redirect(request.path)
        if decision == "approved" and version and version.files.filter(scan_status__in=["infected", "pending"]).exists():
            messages.error(request, "Files are infected or still being scanned.")
            return redirect(request.path)
        SubmissionReview.objects.create(product=product, version=version, reviewer=request.user, decision=decision, checklist=checklist, notes=notes, internal_notes=request.POST.get("internal_notes", ""))
        is_update = product.status == "published"
        if decision == "approved":
            if version:
                version.status = ProductVersion.Status.APPROVED
                version.save(update_fields=["status"])
                version.make_current()
            from apps.api.webhooks import emit

            event_data = {"product": {"id": product.pk, "title": product.title, "url": request.build_absolute_uri(product.get_absolute_url())}, "version": version.version if version else None}
            if not is_update:
                product.publish()
                emit("product.approved", product.vendor.user, event_data)
            elif version:
                notify_buyers_of_update.delay(version.pk)
                emit("product.updated", product.vendor.user, {**event_data, "release_type": version.release_type, "release_notes": version.release_notes})
        else:
            if is_update and version:
                version.status = ProductVersion.Status.REJECTED
                version.save(update_fields=["status"])
            else:
                product.status = decision  # changes_requested | rejected
                product.moderation_note = notes
                product.save(update_fields=["status", "moderation_note"])
        audit(f"product.review.{decision}", request=request, target=product, version=version.version if version else "")
        notify(product.vendor.user, "product_review_decision", {"product": product, "decision": dict(SubmissionReview.Decision.choices)[decision].lower(), "notes": notes}, url=f"/vendor/products/{product.pk}/")
        messages.success(request, "Decision recorded and vendor notified.")
        return redirect("dashboard:staff_review_queue")
    files = list(version.files.all()) if version else []
    for f in files:
        f.listing = _zip_listing(f) if f.extension == "zip" else None
    return render(request, "dashboard/staff/review_product.html", {
        "product": product, "version": version, "files": files, "checklist": REVIEW_CHECKLIST,
        "history": product.submission_reviews.select_related("reviewer"),
        "vendor_signals": vendor_risk_signals(product.vendor),
        "similar": Product.objects.filter(title__iexact=product.title).exclude(pk=product.pk)[:5],
    })


@reviewer_required
def inspect_file(request, file_id):
    """Read-only source viewer for a file inside a ZIP (code inspection)."""
    pf = get_object_or_404(ProductFile, pk=file_id)
    inner = request.GET.get("path", "")
    content = None
    with pf.file.open("rb") as fh:
        with zipfile.ZipFile(fh) as zf:
            try:
                info = zf.getinfo(inner)
            except KeyError:
                raise Http404
            if info.file_size > 2 * 1024 * 1024:
                content = "(file too large to preview)"
            else:
                content = zf.read(info).decode("utf-8", errors="replace")
    return render(request, "dashboard/staff/inspect_file.html", {"file": pf, "path": inner, "content": content})


@staff_required
def vendor_applications(request):
    status = request.GET.get("status", "pending")
    vendors = VendorProfile.objects.filter(status=status).select_related("user").prefetch_related("documents")
    return render(request, "dashboard/staff/vendors.html", {"vendors": vendors, "status": status, "statuses": VendorProfile.Status.choices})


@staff_required
@require_POST
def vendor_decide(request, pk):
    v = get_object_or_404(VendorProfile, pk=pk)
    action = request.POST.get("action")
    if action == "approve":
        v.is_verified = bool(request.POST.get("verified"))
        v.approve(request.user)
        v.documents.update(status="accepted", reviewed_by=request.user)
        notify(v.user, "vendor_approved", {"vendor": v}, url="/vendor/")
    elif action == "reject":
        v.status = VendorProfile.Status.REJECTED
        v.rejection_reason = request.POST.get("reason", "")[:1000]
        v.save(update_fields=["status", "rejection_reason"])
        notify(v.user, "vendor_rejected", {"vendor": v})
    elif action == "suspend":
        v.status = VendorProfile.Status.SUSPENDED
        v.save(update_fields=["status"])
    elif action == "restrict":
        v.can_sell = not v.can_sell
        v.save(update_fields=["can_sell"])
    audit(f"vendor.{action}", request=request, target=v)
    messages.success(request, f"{v.store_name}: {action} done.")
    return redirect(request.META.get("HTTP_REFERER") or "dashboard:staff_vendors")


@staff_required
def withdrawals(request):
    from apps.finance import services as fin

    from apps.finance.models import PayoutMethod

    if request.method == "POST" and request.POST.get("action") == "method":
        m = get_object_or_404(PayoutMethod, pk=request.POST.get("method_id"))
        m.is_enabled = request.POST.get("enabled") == "1"
        m.save(update_fields=["is_enabled"])
        audit("payout_method." + ("enabled" if m.is_enabled else "disabled"), request=request, target=m)
        from apps.vendors.models import VendorProfile

        affected = VendorProfile.objects.filter(payout_method=m.code).count() if not m.is_enabled else 0
        messages.success(request, f"{m.name} {'enabled' if m.is_enabled else 'disabled'}." + (f" {affected} vendor(s) must choose another method." if affected else ""))
        return redirect("dashboard:staff_withdrawals")
    if request.method == "POST":
        w = get_object_or_404(Withdrawal, pk=request.POST.get("id"))
        action = request.POST.get("action")
        try:
            if action == "approve" and w.status == "requested":
                w.status = Withdrawal.Status.APPROVED
                w.save(update_fields=["status"])
            elif action == "paid":
                fin.mark_withdrawal_paid(w, request.user, request.POST.get("reference", ""))
            elif action == "reject":
                fin.reject_withdrawal(w, request.user, request.POST.get("reason", "Rejected"))
            elif action == "auto":
                fin.process_automated_payout(w, request.user)
            audit(f"withdrawal.{action}", request=request, target=w)
            if w.vendor:
                notify(w.vendor.user, "withdrawal_update", {"withdrawal": w}, url="/vendor/earnings/")
        except Exception as e:  # noqa: BLE001
            messages.error(request, str(e))
        return redirect("dashboard:staff_withdrawals")
    return render(request, "dashboard/staff/withdrawals.html", {"withdrawals": Withdrawal.objects.select_related("vendor", "affiliate").order_by("status", "-created_at")[:100],
                                                              "methods": PayoutMethod.objects.order_by("order", "name")})


REPORTS = {
    "sales_by_product": ("Sales by product", lambda q: q.values("product_title").annotate(sales=Count("id"), net=Sum("net_amount"), commission=Sum("commission_amount")).order_by("-net")),
    "sales_by_category": ("Sales by category", lambda q: q.values("product__primary_category__name").annotate(sales=Count("id"), net=Sum("net_amount")).order_by("-net")),
    "sales_by_vendor": ("Sales by vendor", lambda q: q.values("vendor__store_name").annotate(sales=Count("id"), net=Sum("net_amount"), earnings=Sum("vendor_earning"), commission=Sum("commission_amount")).order_by("-net")),
    "sales_by_country": ("Sales by country", lambda q: q.values("order__country").annotate(sales=Count("id"), net=Sum("net_amount"), tax=Sum("tax")).order_by("-net")),
    "sales_by_payment_method": ("Sales by payment method", lambda q: q.values("order__payments__gateway").annotate(sales=Count("id"), net=Sum("net_amount")).order_by("-net")),
    "tax": ("Tax report", lambda q: q.values("order__country", "order__tax_name", "order__tax_rate").annotate(taxable=Sum("net_amount"), tax=Sum("tax")).order_by("order__country")),
    "refunds": ("Refunds & disputes", lambda q: q.filter(refunded_amount__gt=0).values("product_title", "vendor__store_name").annotate(n=Count("id"), refunded=Sum("refunded_amount")).order_by("-refunded")),
}


@staff_required
def reports(request):
    key = request.GET.get("report", "sales_by_product")
    start = date.fromisoformat(request.GET.get("start") or (date.today() - timedelta(days=30)).isoformat())
    end = date.fromisoformat(request.GET.get("end") or date.today().isoformat())
    base = OrderItem.objects.filter(order__paid_at__date__gte=start, order__paid_at__date__lte=end).exclude(order__status__in=["pending", "failed", "cancelled"])
    title, fn = REPORTS.get(key, REPORTS["sales_by_product"])
    rows = list(fn(base)[:1000])
    cols = list(rows[0].keys()) if rows else []
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="{key}-{start}-{end}.csv"'
        w = csv.writer(resp)
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] for c in cols])
        return resp
    return render(request, "dashboard/staff/reports.html", {"rows": rows, "cols": cols, "key": key, "title": title, "reports": [(k, v[0]) for k, v in REPORTS.items()], "start": start, "end": end})


@staff_required
def audit_log(request):
    qs = AuditLog.objects.select_related("actor")
    if q := request.GET.get("q"):
        qs = qs.filter(Q(action__icontains=q) | Q(target_repr__icontains=q) | Q(actor__email__icontains=q))
    return render(request, "dashboard/staff/audit.html", {"logs": qs[:200], "q": request.GET.get("q", "")})
