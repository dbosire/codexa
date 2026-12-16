from celery import shared_task


@shared_task
def release_matured_earnings():
    from .services import release_matured

    return release_matured()


@shared_task
def run_scheduled_payouts():
    """Daily: on Mondays (weekly) and the 1st (monthly) queue withdrawals for vendors who chose automatic payouts."""
    from .services import run_scheduled_payouts as run

    return [w.reference for w in run()]
