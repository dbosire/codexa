from celery import shared_task
from django.utils import timezone


@shared_task
def expire_licences():
    from .models import Licence

    n = 0
    for lic in Licence.objects.filter(status=Licence.Status.ACTIVE, expires_at__lt=timezone.now()):
        lic.set_status(Licence.Status.EXPIRED, "Validity period ended")
        n += 1
    return n


@shared_task
def remind_support_expiry(days_before=14):
    """Daily: remind buyers 14 days before item support ends, and the day after it ends, with a renew link."""
    from datetime import timedelta

    from apps.messaging.services import notify

    from .models import Licence

    now = timezone.now()
    windows = {
        "support_expiring": (now + timedelta(days=days_before - 1), now + timedelta(days=days_before)),
        "support_expired": (now - timedelta(days=1), now),
    }
    sent = 0
    for key, (start, end) in windows.items():
        qs = Licence.objects.filter(status=Licence.Status.ACTIVE, customer__isnull=False, supported_until__gte=start, supported_until__lt=end,
                                    product__support_months__gt=0, product__support_extension_months__gt=0).select_related("product", "customer", "licence_type")
        for lic in qs:
            if lic.can_renew_support:
                notify(lic.customer, key, {"licence": lic}, url="/account/downloads/")
                sent += 1
    return sent
