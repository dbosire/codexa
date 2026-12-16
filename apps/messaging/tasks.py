from celery import shared_task


@shared_task
def send_announcement(announcement_id):
    from apps.accounts.models import User

    from .models import Announcement
    from .services import notify

    a = Announcement.objects.get(pk=announcement_id)
    if a.sent:
        return 0
    users = User.objects.filter(account_status="active")
    if a.audience == "vendors":
        users = users.filter(vendor_profile__status="approved")
    elif a.audience == "customers":
        users = users.filter(vendor_profile__isnull=True)
    n = 0
    for u in users.iterator():
        notify(u, "announcement", {"announcement": a}, url="/account/notifications/")
        n += 1
    a.sent = True
    a.save(update_fields=["sent"])
    return n
