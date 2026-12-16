"""Usage metering for hosted-API products.

The vendor's API receives the buyer's key (their Codexa licence key or purchase code) and asks
Codexa, with the vendor's own API key, whether to serve the call:

    POST /api/v1/metering/authorize/  {"api_key": "CDX-…", "units": 1}
    → 200 {"allowed": true, "remaining": 9873, ...}   or   429 {"allowed": false, "reason": "quota_exceeded"}

Counting is atomic (UPDATE … SET calls = calls + n), so concurrent calls can't overrun the quota.
"""
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import ApiUsage
from .services import find_licence


def _reset_at():
    now = timezone.now()
    first_next = (now.replace(day=1) + timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return first_next.isoformat()


def _rate_ok(lic):
    if not lic.rate_limit_per_minute:
        return True
    key = f"apirate:{lic.pk}:{datetime.now():%Y%m%d%H%M}"
    try:
        n = cache.incr(key)
    except ValueError:
        cache.add(key, 0, 70)
        n = cache.incr(key)
    return n <= lic.rate_limit_per_minute


def authorize(code, vendor, units=1):
    units = max(1, min(int(units or 1), 10_000))
    lic = find_licence(code)
    if not lic or (vendor is not None and lic.product.vendor_id != vendor.pk):
        return {"allowed": False, "reason": "invalid_key"}, 403
    if lic.product.kind != "api":
        return {"allowed": False, "reason": "not_an_api_product"}, 400
    if not lic.is_valid:
        return {"allowed": False, "reason": f"licence_{lic.status}"}, 403
    period = timezone.now().strftime("%Y-%m")
    usage, _ = ApiUsage.objects.get_or_create(licence=lic, period=period)
    base = {"plan": lic.licence_type.name, "quota": lic.monthly_quota, "period": period, "reset_at": _reset_at()}
    if not _rate_ok(lic):
        ApiUsage.objects.filter(pk=usage.pk).update(rejected=F("rejected") + units)
        return {**base, "allowed": False, "reason": "rate_limited", "retry_after_seconds": 60 - timezone.now().second}, 429
    with transaction.atomic():
        qs = ApiUsage.objects.filter(pk=usage.pk)
        if lic.monthly_quota:
            qs = qs.filter(calls__lte=lic.monthly_quota - units)
        updated = qs.update(calls=F("calls") + units, last_call_at=timezone.now())
    usage.refresh_from_db()
    if not updated:
        ApiUsage.objects.filter(pk=usage.pk).update(rejected=F("rejected") + units)
        return {**base, "allowed": False, "reason": "quota_exceeded", "used": usage.calls, "remaining": 0}, 429
    remaining = (lic.monthly_quota - usage.calls) if lic.monthly_quota else None
    return {**base, "allowed": True, "used": usage.calls, "remaining": remaining}, 200


def usage_summary(lic, months=6):
    return [{"period": u.period, "calls": u.calls, "rejected": u.rejected} for u in lic.api_usage.all()[:months]]
