"""Product search & discovery.

The default backend uses the relational database (works on SQLite/MySQL/PostgreSQL).
For large catalogues set SEARCH_BACKEND to an OpenSearch/Elasticsearch implementation
with the same `search()` signature; the views and API only depend on this module.
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone

from .models import Category, Product, SearchQuery

SORTS = {
    "relevance": None,
    "popular": ["-sales_count", "-rating_avg"],
    "trending": ["-trending_score", "-sales_count"],
    "newest": ["-published_at"],
    "updated": ["-last_updated_at"],
    "rating": ["-rating_avg", "-rating_count"],
    "price_asc": ["price"],
    "price_desc": ["-price"],
}


def _dec(v):
    try:
        return Decimal(v)
    except (InvalidOperation, TypeError):
        return None


def search(params, user=None, log=True):
    qs = Product.objects.published().select_related("vendor", "primary_category")
    q = (params.get("q") or "").strip()

    if q:
        terms = [t for t in q.split() if t]
        cond = Q()
        for t in terms:
            cond &= (
                Q(title__icontains=t) | Q(short_description__icontains=t) | Q(keywords__icontains=t)
                | Q(tags__name__icontains=t) | Q(frameworks__icontains=t) | Q(languages__icontains=t)
                | Q(vendor__store_name__icontains=t) | Q(primary_category__name__icontains=t)
                | Q(industries__name__icontains=t) | Q(modules__icontains=t) | Q(host_platform__icontains=t)
            )
        qs = qs.filter(cond).distinct()
        qs = qs.annotate(
            relevance=Case(
                When(title__iexact=q, then=Value(100)),
                When(title__istartswith=q, then=Value(60)),
                When(title__icontains=q, then=Value(40)),
                When(tags__name__iexact=q, then=Value(30)),
                default=Value(0),
                output_field=IntegerField(),
            )
        )

    if slug := params.get("category"):
        cat = Category.objects.filter(slug=slug, is_active=True).first()
        if cat:
            ids = cat.descendant_ids()
            qs = qs.filter(Q(primary_category_id__in=ids) | Q(categories__id__in=ids)).distinct()
    if item_type := params.get("type"):
        qs = qs.filter(item_type=item_type)
    if industry := params.get("industry"):
        qs = qs.filter(industries__slug=industry).distinct()
    if params.get("installation") in ("1", "true", "on"):
        qs = qs.filter(installation_price__isnull=False)
    if params.get("mobile_app") in ("1", "true", "on"):
        qs = qs.filter(includes_mobile_app=True)
    if params.get("white_label") in ("1", "true", "on"):
        qs = qs.filter(white_label=True)
    if deployment := params.get("deployment"):
        qs = qs.filter(deployment__in=[deployment, "both"])
    if tag := params.get("tag"):
        qs = qs.filter(tags__slug=tag)
    if vendor := params.get("vendor"):
        qs = qs.filter(vendor__slug=vendor)
    if (mn := _dec(params.get("min_price"))) is not None:
        qs = qs.filter(price__gte=mn)
    if (mx := _dec(params.get("max_price"))) is not None:
        qs = qs.filter(price__lte=mx)
    if params.get("free") in ("1", "true", "on"):
        qs = qs.filter(is_free=True)
    if params.get("on_sale") in ("1", "true", "on"):
        qs = qs.filter(sale_price__isnull=False)
    if (r := _dec(params.get("rating"))) is not None:
        qs = qs.filter(rating_avg__gte=r)
    if (s := params.get("min_sales")) and str(s).isdigit():
        qs = qs.filter(sales_count__gte=int(s))
    for field in ("languages", "frameworks", "platforms", "compatible_with"):
        if val := params.get(field):
            qs = qs.filter(**{f"{field}__icontains": val})
    if days := params.get("released_within"):
        if str(days).isdigit():
            qs = qs.filter(published_at__gte=timezone.now() - timedelta(days=int(days)))
    if days := params.get("updated_within"):
        if str(days).isdigit():
            qs = qs.filter(last_updated_at__gte=timezone.now() - timedelta(days=int(days)))
    # Category attribute filters: attr_<key>=value
    for key, val in params.items():
        if key.startswith("attr_") and val:
            qs = qs.filter(**{f"attributes__{key[5:]}__icontains": val})

    sort = params.get("sort") or ("relevance" if q else "popular")
    order = SORTS.get(sort)
    if order is None:
        order = ["-relevance", "-sales_count"] if q else ["-sales_count"]
    qs = qs.order_by(*order, "-id")

    if log and q:
        SearchQuery.objects.create(term=q.lower()[:200], user=user if user and user.is_authenticated else None, results=qs.count())
    return qs


def autocomplete(term, limit=8):
    term = (term or "").strip()
    if len(term) < 2:
        return []
    products = Product.objects.published().filter(Q(title__icontains=term) | Q(tags__name__icontains=term)).distinct().order_by("-sales_count")[:limit]
    cats = Category.objects.filter(is_active=True, name__icontains=term)[:3]
    out = [{"type": "category", "label": c.name, "url": c.get_absolute_url()} for c in cats]
    out += [{"type": "product", "label": p.title, "url": p.get_absolute_url(), "vendor": p.vendor.store_name, "price": str(p.current_price), "thumb": p.thumbnail.url if p.thumbnail else ""} for p in products]
    return out


def popular_searches(days=30, limit=10):
    from django.db.models import Count

    since = timezone.now() - timedelta(days=days)
    return list(
        SearchQuery.objects.filter(created_at__gte=since, results__gt=0).values("term").annotate(n=Count("id")).order_by("-n")[:limit]
    )


def related_products(product, limit=6):
    tag_ids = list(product.tags.values_list("id", flat=True))
    qs = Product.objects.published().exclude(pk=product.pk).filter(Q(primary_category=product.primary_category) | Q(tags__in=tag_ids)).distinct()
    return qs.order_by("-sales_count", "-rating_avg")[:limit]


def also_bought(product, limit=6):
    from apps.orders.models import OrderItem

    order_ids = OrderItem.objects.filter(product=product, order__status="paid").values_list("order_id", flat=True)[:500]
    ids = (
        OrderItem.objects.filter(order_id__in=list(order_ids)).exclude(product=product)
        .values_list("product_id", flat=True)
    )
    from collections import Counter

    top = [pid for pid, _ in Counter(ids).most_common(limit)]
    return list(Product.objects.published().filter(pk__in=top))


def recommendations_for(user, limit=8):
    """Personalised: categories of recently viewed / purchased products, excluding owned items."""
    from apps.orders.models import OrderItem

    if not user.is_authenticated:
        return Product.objects.published().order_by("-trending_score", "-sales_count")[:limit]
    owned = set(OrderItem.objects.filter(order__user=user, order__status="paid").values_list("product_id", flat=True))
    cat_ids = set(user.recently_viewed.values_list("product__primary_category_id", flat=True)[:20])
    cat_ids |= set(Product.objects.filter(pk__in=owned).values_list("primary_category_id", flat=True))
    qs = Product.objects.published().exclude(pk__in=owned)
    if cat_ids:
        qs = qs.filter(primary_category_id__in=cat_ids)
    return qs.order_by("-trending_score", "-rating_avg")[:limit]


def refresh_trending_scores():
    """Score = weighted sales/views in the last 7 days (run from a periodic task)."""
    from django.db.models import Sum

    from .models import ProductStat

    since = timezone.localdate() - timedelta(days=7)
    rows = ProductStat.objects.filter(date__gte=since).values("product_id").annotate(s=Sum("sales"), v=Sum("views"), c=Sum("add_to_cart"))
    Product.objects.update(trending_score=0)
    for r in rows:
        Product.objects.filter(pk=r["product_id"]).update(trending_score=(r["s"] or 0) * 10 + (r["c"] or 0) * 3 + (r["v"] or 0) * 0.2)
