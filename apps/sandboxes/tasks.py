from celery import shared_task
from django.utils import timezone


@shared_task
def expire_sandboxes():
    from .models import SandboxSession
    from .services import destroy

    n = 0
    for s in SandboxSession.objects.filter(status__in=["ready", "provisioning"], expires_at__lte=timezone.now()).select_related("config")[:200]:
        destroy(s)
        n += 1
    return n
