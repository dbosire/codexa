from celery import shared_task
from django.utils import timezone


@shared_task
def deliver_webhook(delivery_id):
    from .models import WebhookDelivery
    from .webhooks import deliver

    d = WebhookDelivery.objects.select_related("endpoint", "endpoint__user").filter(pk=delivery_id).first()
    if d:
        deliver(d)


@shared_task
def retry_failed_webhooks():
    from .models import WebhookDelivery
    from .webhooks import deliver

    due = WebhookDelivery.objects.filter(delivered=False, next_attempt_at__lte=timezone.now(), endpoint__is_active=True).select_related("endpoint", "endpoint__user")[:500]
    for d in due:
        deliver(d)
