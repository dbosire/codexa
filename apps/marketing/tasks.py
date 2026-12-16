from datetime import timedelta

from celery import shared_task
from django.db.models import Q
from django.utils import timezone

RETRY_EVERY = timedelta(hours=20)


@shared_task
def renew_subscriptions():
    """Charge subscriptions due in the next 24h; retry failures daily during the grace period."""
    from .models import Subscription
    from .services import charge_renewal

    now = timezone.now()
    due = (
        Subscription.objects.filter(auto_renew=True, status__in=["active", "past_due"], current_period_end__lte=now + timedelta(days=1))
        .filter(renewal_attempts__lt=Subscription.MAX_ATTEMPTS)
        .filter(Q(last_renewal_attempt_at__isnull=True) | Q(last_renewal_attempt_at__lt=now - RETRY_EVERY))
        .exclude(payments__status__in=["pending", "initiated"], payments__created_at__gte=now - timedelta(hours=1))
        .select_related("plan", "user")
    )
    n = 0
    for sub in due:
        if sub.plan.is_free or sub.plan.price == 0:
            from .services import activate_subscription

            activate_subscription(sub)
        else:
            charge_renewal(sub)
        n += 1
    return n


@shared_task
def process_subscription_expiry():
    from apps.messaging.services import notify

    from .models import Subscription

    now = timezone.now()
    # Heads-up for members who turned auto-renew off (or who must renew manually).
    for sub in Subscription.objects.filter(status="active", expiry_notified=False, current_period_end__lte=now + timedelta(days=3)):
        if not sub.auto_renew or not sub.can_auto_charge:
            notify(sub.user, "subscription_expiring", {"subscription": sub}, url=f"/membership/renew/{sub.pk}/")
        sub.expiry_notified = True
        sub.save(update_fields=["expiry_notified"])
    # Period over and not renewed: auto-renew members get a grace period, others expire.
    for sub in Subscription.objects.filter(status="active", current_period_end__lt=now):
        if sub.auto_renew and sub.renewal_attempts < Subscription.MAX_ATTEMPTS:
            sub.status = Subscription.Status.PAST_DUE
            sub.grace_until = sub.current_period_end + timedelta(days=Subscription.GRACE_DAYS)
            sub.save(update_fields=["status", "grace_until"])
        else:
            sub.status = Subscription.Status.EXPIRED
            sub.save(update_fields=["status"])
    Subscription.objects.filter(status="past_due", grace_until__lt=now).update(status="expired")
