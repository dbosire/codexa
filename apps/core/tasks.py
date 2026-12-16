import logging
from decimal import Decimal

import requests
from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

log = logging.getLogger(__name__)
MAX_DAILY_MOVE = Decimal("0.15")  # reject feed values that moved >15% (bad data guard)


def fetch_rates():
    """Return {code: rate per 1 USD} from the configured feed (default: open.er-api.com, no key needed)."""
    url = settings.EXCHANGE_RATE_URL.format(base=settings.BASE_CURRENCY)
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    data = r.json()
    rates = data.get("rates") or data.get("conversion_rates")
    if not rates:
        raise ValueError(f"Unexpected exchange-rate response: {list(data)[:5]}")
    return {k.upper(): Decimal(str(v)) for k, v in rates.items()}


@shared_task
def sync_exchange_rates(rates=None):
    from apps.core.utils import audit

    from .models import Currency

    rates = rates or fetch_rates()
    updated, skipped = [], []
    for cur in Currency.objects.filter(auto_update=True).exclude(code=settings.BASE_CURRENCY):
        market = rates.get(cur.code)
        if not market or market <= 0:
            skipped.append(f"{cur.code}: missing")
            continue
        new = (market * (1 + cur.markup_percent / 100)).quantize(Decimal("0.000001"))
        if cur.rate_updated_at and cur.rate_to_base and abs(new - cur.rate_to_base) / cur.rate_to_base > MAX_DAILY_MOVE:
            skipped.append(f"{cur.code}: {cur.rate_to_base} → {new} exceeds safety limit")
            continue
        old = cur.rate_to_base
        cur.rate_to_base = new
        cur.rate_updated_at = timezone.now()
        cur.save(update_fields=["rate_to_base", "rate_updated_at", "updated_at"])
        cache.delete(f"currency:{cur.code}")
        updated.append(f"{cur.code}: {old} → {new}")
    if updated or skipped:
        audit("currency.rates_synced", updated=updated, skipped=skipped)
    for s in skipped:
        log.warning("Exchange rate not updated - %s", s)
    return {"updated": updated, "skipped": skipped}
