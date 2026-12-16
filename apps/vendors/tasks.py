from celery import shared_task


@shared_task
def refresh_reputations():
    from .reputation import refresh_all

    return refresh_all()
