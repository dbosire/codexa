from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Product
from apps.catalog.search import popular_searches, recommendations_for
from apps.cms.models import Banner, HomeSection
from apps.vendors.models import VendorProfile

from .models import CookieConsent, Currency, DataRequest
from .utils import client_ip


def _section_items(section):
    qs = Product.objects.published().select_related("vendor", "primary_category")
    k = section.kind
    if k == "featured":
        qs = qs.filter(is_featured=True).order_by("-sales_count")
    elif k == "trending":
        qs = qs.order_by("-trending_score", "-sales_count")
    elif k == "newest":
        qs = qs.order_by("-published_at")
    elif k == "editors":
        qs = qs.filter(is_editors_pick=True)
    elif k == "free":
        qs = qs.filter(is_free=True)
    elif k == "category" and section.category:
        qs = qs.filter(primary_category_id__in=section.category.descendant_ids()).order_by("-sales_count")
    elif k == "categories":
        return Category.objects.filter(is_active=True, is_featured=True)[: section.limit]
    elif k == "vendors":
        return VendorProfile.objects.filter(status="approved", is_featured=True)[: section.limit]
    return qs[: section.limit]


def home(request):
    sections = [{"section": s, "items": _section_items(s)} for s in HomeSection.objects.filter(is_active=True)]
    if not sections:  # sensible defaults before admins configure the homepage
        sections = [
            {"section": HomeSection(title="Featured this week", kind="featured", limit=8), "items": Product.objects.published().filter(is_featured=True)[:8]},
            {"section": HomeSection(title="Trending now", kind="trending", limit=8), "items": Product.objects.published().order_by("-trending_score", "-sales_count")[:8]},
            {"section": HomeSection(title="Fresh releases", kind="newest", limit=8), "items": Product.objects.published().order_by("-published_at")[:8]},
        ]
    from django.db.models import Count, Q

    from apps.catalog.models import ITEM_TYPE_INFO, Industry
    from apps.catalog.views import TYPE_URL

    published = Product.objects.published()
    type_counts = dict(published.values_list("item_type").annotate(n=Count("id")))
    featured_categories = list(Category.objects.filter(parent__isnull=True, is_active=True)[:18])
    for c in featured_categories:
        ids = c.descendant_ids()
        c.item_count = published.filter(Q(primary_category_id__in=ids) | Q(categories__in=ids)).distinct().count()
    def top(t):
        return published.filter(item_type=t).order_by("-is_featured", "-sales_count").first()

    offer_slides = [
        {"key": "systems", "label": "Systems", "icon": "cube", "url": TYPE_URL["system"], "title": "Complete business systems", "count": type_counts.get("system", 0),
         "text": "Ready-to-run software for schools, hospitals, shops, SACCOs, hotels and more - install it yourself or have the author set it up.",
         "bullets": ["Admin panels, user roles & listed modules", "Live demos with demo logins", "Optional installation by the author"], "item": top("system"),
         "chips": [i.name for i in Industry.objects.filter(products__item_type="system", products__status="published").distinct()[:5]]},
        {"key": "apps", "label": "Apps", "icon": "mobile", "url": TYPE_URL["app"], "title": "Web, mobile & SaaS apps", "count": type_counts.get("app", 0),
         "text": "Launch faster with apps you can rebrand - Flutter, React Native, Laravel and Next.js, with admin panels included.",
         "bullets": ["White-label & multi-tenant options", "Android, iOS and web", "Full source code"], "item": top("app"), "chips": ["Flutter", "React Native", "Laravel", "Next.js"]},
        {"key": "plugins", "label": "Plugins", "icon": "plug", "url": TYPE_URL["plugin"], "title": "Plugins & extensions", "count": type_counts.get("plugin", 0),
         "text": "Add M-Pesa, SMS, currencies and new features to the platforms you already use.",
         "bullets": ["Checked for the platform versions you run", "Automatic updates in your dashboard", "Licence keys per site"], "item": top("plugin"),
         "chips": list(dict.fromkeys(published.filter(item_type="plugin").exclude(host_platform="").values_list("host_platform", flat=True)))[:5]},
        {"key": "themes", "label": "Themes & UI", "icon": "layout", "url": TYPE_URL["theme"], "title": "Themes, templates & UI kits", "count": type_counts.get("theme", 0) + type_counts.get("design", 0),
         "text": "WordPress themes, admin dashboards, landing pages and Figma kits - designed by independent studios.",
         "bullets": ["Live previews on every device size", "Dark mode & accessibility built in", "Figma source files"], "item": top("theme") or top("design"), "chips": ["WordPress", "Tailwind", "Bootstrap", "Figma"]},
        {"key": "developers", "label": "Developers", "icon": "code", "url": "/api/docs/", "title": "APIs & licence verification", "count": type_counts.get("api", 0),
         "text": "Sell hosted APIs with metered keys, and verify every buyer's purchase code from inside your software.", "code": True,
         "bullets": [], "item": None, "chips": []},
        {"key": "authors", "label": "For authors", "icon": "ai", "url": "/sell/apply/", "title": "Sell on Codexa", "count": None,
         "text": "Keep 60% of every sale on a flat 60:40 split. Licensing, updates, refunds, AI listing help and M-Pesa payouts are built in.",
         "stats": [("60%", "to authors"), ("14 days", "refund window"), ("M-Pesa", "payouts")],
         "bullets": ["AI code review & listing assistant", "Reputation badges that win buyers", "Bundles, coupons & affiliates"], "item": None, "chips": []},
    ]
    return render(request, "core/home.html", {
        "offer_slides": offer_slides,
        "type_tiles": [{"key": k, "title": v[0], "tagline": v[1], "icon": v[2], "url": TYPE_URL[k], "count": type_counts.get(k, 0)}
                       for k, v in ITEM_TYPE_INFO.items() if k in ("system", "app", "plugin", "theme", "design", "api")],
        "top_systems": published.filter(item_type="system").order_by("-is_featured", "-sales_count")[:6],
        "industries": Industry.objects.annotate(n=Count("products", filter=Q(products__status="published"))).filter(n__gt=0).order_by("order"),
        "hero_banners": Banner.live("home_hero"),
        "promo_banners": Banner.live("home_promo"),
        "sections": sections,
        "featured_categories": featured_categories,
        "recommended": recommendations_for(request.user, 4) if request.user.is_authenticated else [],
        "popular_searches": popular_searches(limit=6),
        "stats": {
            "products": Product.objects.published().count(),
            "vendors": VendorProfile.objects.filter(status="approved").count(),
        },
    })


@require_POST
def set_currency(request):
    code = request.POST.get("currency", "USD").upper()
    if Currency.objects.filter(code=code, is_active=True).exists():
        request.session["currency"] = code
        if request.user.is_authenticated:
            request.user.preferred_currency = code
            request.user.save(update_fields=["preferred_currency"])
    return redirect(request.POST.get("next") or "/")


@require_POST
def cookie_consent(request):
    analytics = request.POST.get("analytics") == "1"
    marketing = request.POST.get("marketing") == "1"
    if not request.session.session_key:
        request.session.save()
    CookieConsent.objects.create(user=request.user if request.user.is_authenticated else None, session_key=request.session.session_key, analytics=analytics, marketing=marketing, ip_address=client_ip(request))
    request.session["consent"] = {"analytics": analytics, "marketing": marketing}
    resp = JsonResponse({"ok": True}) if request.headers.get("x-requested-with") == "XMLHttpRequest" else redirect(request.POST.get("next") or "/")
    resp.set_cookie("cdx_consent", f"a{int(analytics)}m{int(marketing)}", max_age=60 * 60 * 24 * 180, samesite="Lax", secure=not settings.DEBUG)
    return resp


@login_required
def privacy_center(request):
    if request.method == "POST":
        kind = request.POST.get("kind")
        if kind in DataRequest.Kind.values:
            DataRequest.objects.create(user=request.user, kind=kind, details=request.POST.get("details", "")[:3000])
            messages.success(request, "Request received. We respond within 30 days as required by the Data Protection Act.")
        return redirect("core:privacy_center")
    return render(request, "core/privacy_center.html", {"requests": request.user.data_requests.all()})


@login_required
def export_my_data(request):
    """Immediate machine-readable export (right of access / portability)."""
    import json

    u = request.user
    data = {
        "account": {"email": u.email, "name": u.get_full_name(), "display_name": u.display_name, "phone": u.phone, "country": u.country, "joined": u.date_joined.isoformat()},
        "orders": [{"number": o.number, "status": o.status, "total": str(o.total), "date": o.created_at.isoformat(), "items": [i.product_title for i in o.items.all()]} for o in u.orders.all()],
        "licences": [{"key": l.key, "product": l.product.title, "status": l.status} for l in u.licences.select_related("product")],
        "reviews": [{"product": r.product.title, "rating": r.rating, "body": r.body} for r in u.reviews.select_related("product")],
        "tickets": [{"number": t.number, "subject": t.subject} for t in u.tickets.all()],
    }
    resp = HttpResponse(json.dumps(data, indent=2), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="codexa-my-data.json"'
    return resp


def robots_txt(request):
    lines = ["User-agent: *", "Disallow: /admin/", "Disallow: /account/", "Disallow: /vendor/", "Disallow: /staff/", "Disallow: /cart/", "Disallow: /checkout/", "Disallow: /downloads/", f"Sitemap: {settings.SITE_URL}/sitemap.xml"]
    return HttpResponse("\n".join(lines), content_type="text/plain")


def health(request):
    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
        db = "ok"
    except Exception as e:  # noqa: BLE001
        db = str(e)
    return JsonResponse({"status": "ok" if db == "ok" else "degraded", "database": db}, status=200 if db == "ok" else 503)


def manifest(request):
    return JsonResponse({
        "name": "Codexa", "short_name": "Codexa", "start_url": "/", "display": "standalone",
        "background_color": "#0B1020", "theme_color": "#4F46E5", "description": settings.SITE_DESCRIPTION,
        "icons": [{"src": "/static/img/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}],
    })


def service_worker(request):
    js = """
const CACHE='codexa-v3';
self.addEventListener('install',e=>{self.skipWaiting();});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>clients.claim()));});
self.addEventListener('fetch',e=>{
  const r=e.request, url=new URL(r.url);
  // Only our own static assets; CDNs, fonts, downloads and admin go straight to the network untouched.
  if(r.method!=='GET'||url.origin!==self.location.origin||url.pathname.startsWith('/downloads/')||url.pathname.startsWith('/admin/'))return;
  if(!['style','script','image','font'].includes(r.destination))return;
  // Network-first so deploys take effect immediately; the cache is only an offline fallback.
  // Never answer with nothing: if the network fails and nothing is cached, retry once normally.
  e.respondWith(fetch(r).then(res=>{if(res.ok){const cp=res.clone();caches.open(CACHE).then(c=>c.put(r,cp)).catch(()=>{});}return res;})
    .catch(()=>caches.match(r).then(hit=>hit||fetch(r))));
});
self.addEventListener('push',e=>{const d=e.data?e.data.json():{};e.waitUntil(self.registration.showNotification(d.title||'Codexa',{body:d.body||'',data:{url:d.url||'/'}}));});
self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(clients.openWindow(e.notification.data.url));});
"""
    return HttpResponse(js, content_type="application/javascript")
