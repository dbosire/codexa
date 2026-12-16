from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.licensing.models import LicenceType
from apps.reviews.models import Comment, Review

from . import search as search_engine
from .models import Category, CopyrightReport, Product, ProductStat, RecentlyViewed, Tag, Wishlist

PAGE_SIZE = 24


def _paginate(request, qs):
    return Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))


TYPE_SLUGS = {"systems": "system", "apps": "app", "plugins": "plugin", "themes": "theme", "ui-kits": "design", "assets": "asset", "apis": "api", "ai-tools": "ai", "ebooks": "doc"}
TYPE_URL = {t: f"/{s}/" for s, t in TYPE_SLUGS.items()}


def type_landing(request, type_slug):
    """/systems/, /apps/, /plugins/ … - a storefront for one kind of item."""
    from django.http import Http404

    from .models import ITEM_TYPE_INFO, Industry

    item_type = TYPE_SLUGS.get(type_slug)
    if not item_type:
        raise Http404
    title, tagline, icon = ITEM_TYPE_INFO[item_type]
    params = request.GET.copy()
    params["type"] = item_type
    qs = search_engine.search(params, user=request.user, log=False)
    page = _paginate(request, qs)
    base = Product.objects.published().filter(item_type=item_type)
    cat_ids = base.values_list("primary_category_id", flat=True).distinct()
    categories = Category.objects.filter(pk__in=list(cat_ids), is_active=True).order_by("name")
    industries = Industry.objects.filter(products__in=base).distinct()
    return render(request, "catalog/type_landing.html", {
        "item_type": item_type, "type_slug": type_slug, "title": title, "tagline": tagline, "icon": icon,
        "singular_label": {"system": "a business system", "app": "an app", "plugin": "a plugin", "theme": "a theme", "design": "a UI kit",
                           "asset": "creative assets", "api": "an API or SDK", "ai": "an AI tool", "doc": "an eBook or course"}[item_type],
        "page": page, "params": params, "sort": params.get("sort", "popular"), "total": base.count(),
        "categories": categories, "industries": industries,
        "featured": base.filter(Q(is_featured=True) | Q(is_editors_pick=True)).order_by("-sales_count")[:4] if not request.GET else [],
        "with_install": base.filter(installation_price__isnull=False).count(),
        "sorts": [("popular", "Best sellers"), ("rating", "Top rated"), ("newest", "Newest"), ("updated", "Recently updated"), ("price_asc", "Price ↑"), ("price_desc", "Price ↓")],
        "querystring": _qs_without(params, "page", "type"),
    })


def industry(request, slug):
    from .models import ITEM_TYPE_INFO, Industry

    ind = get_object_or_404(Industry, slug=slug)
    params = request.GET.copy()
    params["industry"] = slug
    qs = search_engine.search(params, user=request.user, log=False)
    base = Product.objects.published().filter(industries=ind)
    type_counts = {t: base.filter(item_type=t).count() for t in ITEM_TYPE_INFO}
    return render(request, "catalog/industry.html", {
        "industry": ind, "page": _paginate(request, qs), "params": params, "sort": params.get("sort", "popular"),
        "systems": base.filter(item_type="system").order_by("-sales_count")[:3],
        "type_counts": [(t, ITEM_TYPE_INFO[t][0], n, TYPE_URL[t]) for t, n in type_counts.items() if n],
        "other_industries": Industry.objects.exclude(pk=ind.pk).filter(products__status="published").distinct()[:12],
        "querystring": _qs_without(params, "page", "industry"),
    })


def bundle_detail(request, slug):
    from .models import Bundle

    bundle = get_object_or_404(Bundle.objects.select_related("vendor"), slug=slug)
    if not bundle.is_active and not (request.user.is_authenticated and bundle.vendor.user_id == request.user.pk):
        from django.http import Http404

        raise Http404
    return render(request, "catalog/bundle.html", {"bundle": bundle, "pricing": bundle.pricing(), "vendor": bundle.vendor})


def browse(request):
    params = request.GET.copy()
    q = (params.get("q") or "").strip()
    only_q = set(params.keys()) <= {"q"}
    if q and only_q and params.get("exact") != "1":
        from apps.ai.search import looks_natural

        if looks_natural(q):  # "I need a Laravel school system with M-Pesa" → AI search
            from urllib.parse import urlencode

            return redirect(f"/search/ai/?{urlencode({'q': q})}")
    qs = search_engine.search(params, user=request.user)
    page = _paginate(request, qs)
    for p in page.object_list:
        ProductStat.bump(p, "impressions")
    return render(request, "catalog/browse.html", {
        "page": page, "q": params.get("q", ""), "params": params,
        "sort": params.get("sort", "relevance" if params.get("q") else "popular"),
        "sorts": [("relevance", "Best match"), ("popular", "Best sellers"), ("trending", "Trending"), ("newest", "Newest"), ("updated", "Recently updated"), ("rating", "Top rated"), ("price_asc", "Price: low → high"), ("price_desc", "Price: high → low")],
        "root_categories": Category.objects.filter(parent__isnull=True, is_active=True),
        "popular_searches": search_engine.popular_searches(limit=8),
        "querystring": _qs_without(params, "page"),
    })


def _qs_without(params, *keys):
    p = params.copy()
    for k in keys:
        p.pop(k, None)
    return p.urlencode()


def category(request, slug):
    cat = get_object_or_404(Category, slug=slug, is_active=True)
    params = request.GET.copy()
    params["category"] = slug
    qs = search_engine.search(params, user=request.user, log=False)
    page = _paginate(request, qs)
    from apps.cms.models import Banner

    return render(request, "catalog/category.html", {
        "category": cat,
        "children": cat.children.filter(is_active=True),
        "breadcrumbs": cat.ancestors(include_self=True),
        "attributes": cat.attributes.filter(is_filterable=True),
        "page": page, "params": params, "sort": params.get("sort", "popular"),
        "sorts": [("popular", "Best sellers"), ("trending", "Trending"), ("newest", "Newest"), ("rating", "Top rated"), ("price_asc", "Price ↑"), ("price_desc", "Price ↓")],
        "featured": Product.objects.published().filter(primary_category_id__in=cat.descendant_ids(), is_featured=True)[:4],
        "banners": Banner.live("category").filter(category=cat),
        "querystring": _qs_without(params, "page", "category"),
    })


def tag(request, slug):
    t = get_object_or_404(Tag, slug=slug)
    page = _paginate(request, Product.objects.published().filter(tags=t).order_by("-sales_count"))
    return render(request, "catalog/browse.html", {"page": page, "heading": f"Tagged “{t.name}”", "params": request.GET, "querystring": ""})


def product_detail(request, slug):
    product = get_object_or_404(Product.objects.select_related("vendor", "vendor__user", "primary_category"), slug=slug)
    is_owner = request.user.is_authenticated and product.vendor.user_id == request.user.pk
    if product.status != Product.Status.PUBLISHED and not (is_owner or request.user.is_staff):
        from django.http import Http404

        raise Http404
    version = product.current_version
    Product.objects.filter(pk=product.pk).update(view_count=F("view_count") + 1)
    ProductStat.bump(product, "views")
    owned_licences = []
    in_wishlist = False
    can_review_item = None
    if request.user.is_authenticated:
        RecentlyViewed.objects.update_or_create(user=request.user, product=product)
        in_wishlist = Wishlist.objects.filter(user=request.user, product=product).exists()
        owned_licences = list(request.user.licences.filter(product=product).select_related("licence_type"))
        can_review_item = (
            request.user.orders.filter(status="paid", items__product=product, items__review__isnull=True)
            .values_list("items__pk", flat=True).first()
        )
    options = list(product.licence_options())
    if options:
        licence_rows = [{"lt": o.licence_type, "price": o.effective_price(), "quota": o.monthly_quota, "rate": o.rate_limit_per_minute} for o in options]
    else:  # author hasn't configured licences yet: offer the first two active types at default prices
        licence_rows = [{"lt": lt, "price": product.price_for(lt), "quota": None, "rate": None} for lt in LicenceType.objects.filter(is_active=True)[:2]]
    if product.offers_support_extension:
        for row in licence_rows:
            row["support"] = product.support_extension_price(row["lt"])
            row["with_support"] = row["price"] + row["support"]
    # Compatibility checker (GET ?tech=php&v=8.3)
    from .compat import TECH_LABELS, check

    compat_rows = list(product.compatibility.all())
    compat_result = None
    tech, ver = request.GET.get("tech", ""), request.GET.get("v", "").strip()[:20]
    if tech in TECH_LABELS and ver:
        compat_result = check(product, tech, ver)
        request.session.setdefault("my_stack", {})
        request.session["my_stack"] = {**request.session["my_stack"], tech: ver}
    stack_results = []
    for t, v in (request.session.get("my_stack") or {}).items():
        if any(r.technology == t for r in compat_rows):
            stack_results.append({"tech": TECH_LABELS.get(t, t), "version": v, **check(product, t, v)})
    from django.utils.translation import get_language

    from apps.ai.models import CodeReport

    version_files = version.files.filter(kind__in=["main", "source"]) if version else []
    code_report = CodeReport.objects.filter(product_file__in=version_files, status="done").first() if version else None
    sandbox = getattr(product, "sandbox", None)
    reviews = product.reviews.filter(status=Review.Status.PUBLISHED).select_related("user", "reply")
    rating_breakdown = {i: reviews.filter(rating=i).count() for i in range(5, 0, -1)}
    comments = product.comments.filter(status="visible", parent__isnull=True).select_related("user").prefetch_related("replies__user")
    return render(request, "catalog/product_detail.html", {
        "loc": product.localized(get_language()),
        "compat_rows": compat_rows,
        "compat_result": compat_result,
        "compat_query": {"tech": tech, "v": ver},
        "stack_results": stack_results,
        "technologies": [(k, v) for k, v in TECH_LABELS.items() if any(r.technology == k for r in compat_rows)] or list(TECH_LABELS.items()),
        "bundles": [b for b in product.bundles.filter(is_active=True) if b.is_live and len(b.items()) >= 2][:2],
        "code_report": code_report,
        "sandbox": sandbox if sandbox and sandbox.is_enabled else None,
        "reputation": getattr(product.vendor, "reputation", None),
        "product": product,
        "vendor": product.vendor,
        "vendor_stats": product.vendor.stats(),
        "media": product.media.all(),
        "screenshot_count": sum(1 for m in product.media.all() if m.image) + (1 if product.preview_image else 0),
        "licence_rows": licence_rows,
        "version": version,
        "versions": product.versions.filter(status="approved").order_by("-created_at"),
        "reviews": reviews[:20],
        "rating_breakdown": rating_breakdown,
        "comments": comments,
        "related": search_engine.related_products(product),
        "also_bought": search_engine.also_bought(product),
        "in_wishlist": in_wishlist,
        "owned_licences": owned_licences,
        "can_review_item": can_review_item,
        "is_owner": is_owner,
        "breadcrumbs": product.primary_category.ancestors(include_self=True),
    })


def preview(request, slug):
    """Full-screen live demo frame with device switcher."""
    product = get_object_or_404(Product, slug=slug)
    if not product.demo_url:
        return redirect(product)
    return render(request, "catalog/preview.html", {"product": product})


def autocomplete(request):
    return JsonResponse({"results": search_engine.autocomplete(request.GET.get("q", ""))})


@login_required
@require_POST
def toggle_wishlist(request, slug):
    product = get_object_or_404(Product, slug=slug)
    obj, created = Wishlist.objects.get_or_create(user=request.user, product=product)
    if not created:
        obj.delete()
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"in_wishlist": created})
    messages.success(request, "Saved to your wishlist." if created else "Removed from your wishlist.")
    return redirect(request.META.get("HTTP_REFERER") or product.get_absolute_url())


@login_required
@require_POST
def post_comment(request, slug):
    product = get_object_or_404(Product, slug=slug, status=Product.Status.PUBLISHED)
    body = (request.POST.get("body") or "").strip()
    if not body:
        messages.error(request, "Comment cannot be empty.")
        return redirect(product.get_absolute_url() + "#comments")
    parent = Comment.objects.filter(pk=request.POST.get("parent"), product=product).first()
    c = Comment.objects.create(product=product, user=request.user, parent=parent, body=body[:3000], is_author_reply=product.vendor.user_id == request.user.pk)
    if not c.is_author_reply:
        from apps.messaging.services import notify

        notify(product.vendor.user, "new_comment", {"product": product, "comment": c}, url=product.get_absolute_url() + "#comments")
    messages.success(request, "Comment posted.")
    return redirect(product.get_absolute_url() + "#comments")


def report_copyright(request, slug):
    product = get_object_or_404(Product, slug=slug)
    if request.method == "POST":
        required = ("reporter_name", "reporter_email", "details")
        if all(request.POST.get(k) for k in required) and request.POST.get("sworn_statement"):
            CopyrightReport.objects.create(
                product=product, reporter_name=request.POST["reporter_name"][:120], reporter_email=request.POST["reporter_email"][:254],
                original_work_url=request.POST.get("original_work_url", "")[:200], details=request.POST["details"][:5000], sworn_statement=True,
            )
            messages.success(request, "Thank you. Our legal team will review your report within 2 business days.")
            return redirect(product)
        messages.error(request, "Please complete all fields and confirm the statement.")
    return render(request, "catalog/copyright_report.html", {"product": product})
