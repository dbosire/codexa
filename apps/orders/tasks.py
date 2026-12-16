from datetime import timedelta

from celery import shared_task
from django.utils import timezone


@shared_task
def notify_abandoned_carts(hours=6):
    from apps.messaging.services import notify, notify_email

    from .models import Cart

    cutoff = timezone.now() - timedelta(hours=hours)
    n = 0
    for cart in Cart.objects.filter(is_active=True, abandoned_notified_at__isnull=True, updated_at__lt=cutoff).exclude(items=None):
        ctx = {"cart": cart, "items": list(cart.items.select_related("product"))}
        if cart.user and cart.user.notification_prefs.email_marketing:
            notify(cart.user, "abandoned_cart", ctx, url="/cart/")
        elif cart.email and not cart.user:
            notify_email(cart.email, "abandoned_cart", ctx)
        else:
            continue
        cart.abandoned_notified_at = timezone.now()
        cart.save(update_fields=["abandoned_notified_at"])
        n += 1
    return n
