from django.conf import settings


def site(request):
    from apps.catalog.models import Category
    from apps.cms.models import MenuItem
    from apps.core.models import Currency

    from apps.catalog.models import ITEM_TYPE_INFO, Industry
    from apps.catalog.views import TYPE_URL

    ctx = {
        "nav_types": [{"key": k, "title": v[0], "tagline": v[1], "icon": v[2], "url": TYPE_URL[k]} for k, v in ITEM_TYPE_INFO.items()],
        "nav_industries": Industry.objects.filter(is_featured=True)[:15],
        "SITE_NAME": settings.SITE_NAME,
        "SITE_TAGLINE": settings.SITE_TAGLINE,
        "SITE_DESCRIPTION": settings.SITE_DESCRIPTION,
        "SITE_URL": settings.SITE_URL,
        "GOOGLE_ANALYTICS_ID": settings.GOOGLE_ANALYTICS_ID,
        "GOOGLE_SITE_VERIFICATION": settings.GOOGLE_SITE_VERIFICATION,
        "nav_categories": Category.objects.filter(parent__isnull=True, is_active=True).order_by("order", "name")[:18],
        "footer_menu": MenuItem.objects.filter(menu="footer", is_active=True, parent__isnull=True).order_by("order"),
        "currencies": Currency.objects.filter(is_active=True),
        "active_currency": request.session.get("currency", settings.BASE_CURRENCY) if hasattr(request, "session") else settings.BASE_CURRENCY,
        "cart_count": 0,
        "unread_notifications": 0,
    }
    try:
        from apps.orders.cart import get_cart

        cart = get_cart(request, create=False)
        ctx["cart_count"] = cart.items.count() if cart else 0
    except Exception:  # pragma: no cover - never break page rendering
        pass
    if request.user.is_authenticated:
        ctx["unread_notifications"] = request.user.notifications.filter(is_read=False).count()
        ctx["unread_messages"] = request.user.unread_message_count()
    return ctx
