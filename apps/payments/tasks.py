from datetime import timedelta

from celery import shared_task
from django.utils import timezone


@shared_task
def expire_stale_payments():
    """Re-check pending payments with the provider; expire ones older than 24h."""
    from .models import Payment
    from .services import verify_payment

    now = timezone.now()
    for p in Payment.objects.filter(status__in=["initiated", "pending"], created_at__lt=now - timedelta(minutes=2)).exclude(gateway="bank")[:200]:
        p = verify_payment(p)
        if p.status in ("initiated", "pending") and p.created_at < now - timedelta(hours=24):
            p.status = Payment.Status.EXPIRED
            p.save(update_fields=["status"])


@shared_task
def reconcile_gateway(gateway, date_str):
    """Compare internal successful payments for a day with the provider statement (uploaded CSV)."""
    import csv
    import io
    from datetime import date
    from decimal import Decimal

    from django.db.models import Sum

    from .models import Payment, ReconciliationReport

    d = date.fromisoformat(date_str)
    internal = Payment.objects.filter(gateway=gateway, status="succeeded", verified_at__date=d)
    report, _ = ReconciliationReport.objects.get_or_create(gateway=gateway, date=d)
    report.internal_count = internal.count()
    report.internal_total = internal.aggregate(t=Sum("amount"))["t"] or Decimal("0")
    mismatches = []
    if report.uploaded_statement:
        rows = list(csv.DictReader(io.TextIOWrapper(report.uploaded_statement.open("rb"), encoding="utf-8")))
        receipts = {r.get("receipt") or r.get("Receipt No.") or r.get("id"): r for r in rows}
        report.provider_count = len(receipts)
        report.provider_total = sum(Decimal(str(r.get("amount") or r.get("Paid In") or 0).replace(",", "")) for r in rows)
        ours = {p.provider_receipt: p for p in internal}
        for rc in set(receipts) - set(ours):
            mismatches.append({"receipt": rc, "issue": "In provider statement, missing internally"})
        for rc in set(ours) - set(receipts):
            mismatches.append({"receipt": rc, "issue": "Internal payment not in provider statement"})
    report.mismatches = mismatches
    report.save()
    return len(mismatches)
