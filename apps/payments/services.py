import logging
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.utils import audit, client_ip, money

from .gateways import get_gateway
from .gateways.base import GatewayError, VerifyResult
from .models import Payment, Refund, WebhookEvent

log = logging.getLogger(__name__)
AMOUNT_TOLERANCE = Decimal("1.00")  # KES rounding for M-Pesa


def start_payment(order, gateway_code, request, **kwargs):
    from apps.core.models import Currency

    from .gateways import available_gateways

    if gateway_code not in {g.code for g in available_gateways()}:
        # Blocks disabled gateways and the sandbox gateway outside DEBUG.
        raise GatewayError("This payment method is not available.")
    gateway = get_gateway(gateway_code)
    currency = order.currency
    amount = order.total_charged
    if gateway_code == "mpesa" and currency != "KES":
        kes = Currency.objects.get(code="KES")
        currency, amount = "KES", kes.from_base(order.total)
    previous = order.payments.count()
    payment = Payment.objects.create(
        order=order,
        user=order.user,
        gateway=gateway_code,
        amount=amount,
        currency=currency,
        amount_base=order.total,
        phone=kwargs.get("phone", "") or order.phone,
        attempts=previous + 1,
    )
    audit("payment.initiated", request=request, target=payment, gateway=gateway_code)
    try:
        result = gateway.initiate(payment, request, **kwargs)
    except GatewayError as e:
        payment.status = Payment.Status.FAILED
        payment.failure_reason = str(e)[:255]
        payment.save(update_fields=["status", "failure_reason"])
        raise
    if result.kind == "complete":
        apply_result(payment, gateway.verify(payment))
    return payment, result


@transaction.atomic
def apply_result(payment, result: VerifyResult):
    """Apply a verified provider result exactly once. Downloads unlock only via fulfil_order."""
    from apps.orders.services import fulfil_order

    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == Payment.Status.SUCCEEDED and result.status == "succeeded":
        return payment  # duplicate callback
    if result.status == "succeeded":
        if result.amount is not None and Decimal(result.amount) + AMOUNT_TOLERANCE < payment.amount:
            payment.status = Payment.Status.FAILED
            payment.failure_reason = f"Amount mismatch: received {result.amount} expected {payment.amount}"
            payment.raw = {**payment.raw, "result": result.raw}
            payment.save()
            audit("payment.amount_mismatch", target=payment, received=str(result.amount))
            return payment
        payment.status = Payment.Status.SUCCEEDED
        payment.provider_receipt = result.receipt or payment.provider_receipt
        payment.verified_at = timezone.now()
        payment.raw = {**payment.raw, "result": result.raw}
        from .models import PaymentGatewayConfig

        cfg = PaymentGatewayConfig.objects.filter(code=payment.gateway).first()
        if cfg:
            payment.fee = money(payment.amount_base * cfg.fee_percent / 100 + cfg.fee_fixed)
        try:
            with transaction.atomic():
                payment.save()
        except IntegrityError:
            log.warning("Duplicate provider receipt %s ignored", result.receipt)
            return payment
        if payment.order_id:
            fulfil_order(payment.order_id, payment)
        if payment.subscription_id:
            from apps.marketing.services import activate_subscription

            activate_subscription(payment.subscription, payment)
        audit("payment.succeeded", target=payment, receipt=payment.provider_receipt)
    elif result.status == "failed":
        if payment.status in (Payment.Status.INITIATED, Payment.Status.PENDING):
            payment.status = Payment.Status.FAILED
            payment.failure_reason = (result.reason or "")[:255]
            payment.raw = {**payment.raw, "result": result.raw}
            payment.save()
            if payment.order and payment.order.status == "pending" and not payment.order.payments.filter(status__in=["pending", "initiated", "succeeded"]).exists():
                payment.order.status = "failed"
                payment.order.save(update_fields=["status"])
            if payment.subscription_id and payment.subscription.current_period_end:  # renewal, not first purchase
                from apps.marketing.services import handle_renewal_failure

                handle_renewal_failure(payment.subscription, payment.failure_reason)
    elif result.status in ("reversed", "refunded"):
        handle_reversal(payment, result)
    return payment


def handle_reversal(payment, result):
    from apps.finance.services import post_chargeback
    from apps.support.models import Dispute

    if payment.status == Payment.Status.REVERSED:
        return
    payment.status = Payment.Status.REVERSED if result.status == "reversed" else Payment.Status.REFUNDED
    payment.save(update_fields=["status"])
    if payment.order and result.status == "reversed":
        order = payment.order
        order.status = "disputed"
        order.save(update_fields=["status"])
        for item in order.items.all():
            Dispute.objects.get_or_create(order_item=item, kind=Dispute.Kind.CHARGEBACK, defaults={"customer": order.user, "reason": "Payment provider chargeback", "amount": item.net_amount, "status": Dispute.Status.ESCALATED})
        post_chargeback(order, payment)
        for item in order.items.all():
            if hasattr(item, "licence"):
                item.licence.set_status("suspended", "Chargeback opened")
    audit("payment.reversed", target=payment)


def process_webhook(gateway_code, request):
    gateway = get_gateway(gateway_code)
    event_id, event_type, payload, sig_ok = gateway.parse_webhook(request)
    event_id = event_id or f"noid-{timezone.now().timestamp()}"
    try:
        event, created = WebhookEvent.objects.get_or_create(
            gateway=gateway_code, event_id=event_id,
            defaults={"event_type": event_type, "payload": payload, "signature_valid": sig_ok, "remote_ip": client_ip(request)},
        )
    except IntegrityError:
        return "duplicate"
    if not created and event.processed:
        return "duplicate"
    if not sig_ok:
        event.error = "Invalid signature / untrusted source"
        event.save(update_fields=["error"])
        # Never trust an unsigned callback: fall back to querying the provider directly.
        payment, _ = gateway.handle_webhook(event)
        if payment:
            verify_payment(payment)
        return "unverified"
    try:
        payment, result = gateway.handle_webhook(event)
        if payment and result:
            apply_result(payment, result)
        event.processed = True
        event.processed_at = timezone.now()
        event.save(update_fields=["processed", "processed_at"])
        return "ok"
    except Exception as exc:  # stored for replay
        log.exception("Webhook processing failed")
        event.error = str(exc)
        event.save(update_fields=["error"])
        return "error"


def verify_payment(payment):
    """Poll the provider (used by the status page and the stale-payment task)."""
    if payment.status not in (Payment.Status.INITIATED, Payment.Status.PENDING):
        return payment
    try:
        result = get_gateway(payment.gateway).verify(payment)
    except GatewayError as e:
        log.info("verify %s: %s", payment.reference, e)
        return payment
    if result.status != "pending":
        payment = apply_result(payment, result)
    return payment


@transaction.atomic
def refund_item(order_item, amount_base, reason, by=None, dispute=None):
    """Full or partial refund of one order item, through the original gateway when supported."""
    from apps.finance.services import post_refund

    amount_base = money(amount_base)
    refundable = order_item.net_amount + order_item.tax - order_item.refunded_amount
    if amount_base <= 0 or amount_base > refundable:
        raise ValueError(f"Refund must be between 0 and {refundable}.")
    payment = order_item.order.payments.filter(status__in=[Payment.Status.SUCCEEDED, Payment.Status.PARTIALLY_REFUNDED]).first()
    if not payment:
        raise ValueError("No captured payment found for this order.")
    refund = Refund.objects.create(payment=payment, order_item=order_item, dispute=dispute, amount_base=amount_base, reason=reason, processed_by=by)
    gateway = get_gateway(payment.gateway)
    ratio = (payment.amount / payment.amount_base) if payment.amount_base else Decimal("1")
    try:
        if gateway.supports_refunds:
            refund.provider_reference = gateway.refund(payment, money(amount_base * ratio), reason) or ""
        refund.status = Refund.Status.PROCESSED
    except GatewayError as e:
        refund.status = Refund.Status.PENDING
        refund.error = f"Automated refund failed - process manually: {e}"
    refund.save()

    order_item.refunded_amount += amount_base
    full = order_item.refunded_amount >= order_item.net_amount + order_item.tax
    order_item.status = "refunded" if full else "partially_refunded"
    order_item.save(update_fields=["refunded_amount", "status"])
    payment.refunded_amount += money(amount_base * ratio)
    payment.status = Payment.Status.REFUNDED if payment.refunded_amount >= payment.amount else Payment.Status.PARTIALLY_REFUNDED
    payment.save(update_fields=["refunded_amount", "status"])
    order = order_item.order
    order.status = "refunded" if all(i.status == "refunded" for i in order.items.all()) else "partially_refunded"
    order.save(update_fields=["status"])
    if full and order_item.renews_licence_id:
        # Refunding a support renewal takes the bought support back; the licence itself stays valid.
        order_item.renews_licence.revoke_support(order_item.support_months, f"Support renewal refunded - {reason}")
    elif full and hasattr(order_item, "licence"):
        order_item.licence.set_status("refunded", reason, actor=by)
    post_refund(order_item, amount_base, refund)
    audit("refund.processed", actor=by, target=refund, amount=str(amount_base))
    from apps.api.webhooks import emit

    emit("refund.created", order_item.vendor.user, {
        "refund": refund.reference, "order": order.number, "product": {"id": order_item.product_id, "title": order_item.product_title},
        "amount": str(amount_base), "currency": "USD", "full": full, "reason": reason,
    })
    from apps.messaging.services import notify_order_parties

    notify_order_parties(order_item, "refund_processed", {"refund": refund, "item": order_item})
    return refund
