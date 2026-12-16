import json

from django.contrib import messages
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.orders.models import Order

from .gateways.base import GatewayError
from .models import Payment
from .services import process_webhook, start_payment, verify_payment


def _owns(request, order):
    if request.user.is_authenticated and (order.user_id == request.user.pk or request.user.is_staff):
        return True
    return order.number in request.session.get("guest_orders", [])


def start(request, number, gateway):
    order = get_object_or_404(Order, number=number)
    if not _owns(request, order):
        raise Http404
    if order.is_paid:
        return redirect(order)
    args = request.session.pop("pay_args", {}) if request.method == "GET" else {"phone": request.POST.get("phone", ""), "mode": request.POST.get("mode", "stk_push")}
    kwargs = {}
    if gateway == "mpesa":
        kwargs = {"phone": args.get("phone") or order.phone, "mode": args.get("mode", "stk_push")}
    try:
        payment, result = start_payment(order, gateway, request, **kwargs)
    except (GatewayError, KeyError) as e:
        messages.error(request, f"Payment could not be started: {e}")
        return render(request, "payments/retry.html", {"order": order, "error": str(e)})
    if result.kind == "redirect":
        return redirect(result.redirect_url)
    if result.kind == "complete" or payment.status == Payment.Status.SUCCEEDED:
        return redirect("payments:status", reference=payment.reference)
    request.session[f"pay_{payment.reference}"] = {"kind": result.kind, "message": result.message, "instructions": result.instructions}
    return redirect("payments:status", reference=payment.reference)


def status(request, reference):
    payment = get_object_or_404(Payment.objects.select_related("order"), reference=reference)
    if payment.order and not _owns(request, payment.order):
        raise Http404
    if not payment.order and not (request.user.is_authenticated and (payment.user_id == request.user.pk or request.user.is_staff)):
        raise Http404
    ctx = request.session.get(f"pay_{reference}", {})
    if request.headers.get("accept") == "application/json" or request.GET.get("format") == "json":
        payment = verify_payment(payment) if payment.status in ("pending", "initiated") and payment.gateway != "bank" else payment
        return JsonResponse({"status": payment.status, "reason": payment.failure_reason, "order_url": payment.order.get_absolute_url() if payment.order else "/account/"})
    return render(request, "payments/status.html", {"payment": payment, "order": payment.order, "ctx": ctx})


def provider_return(request, reference):
    """Customer lands here after Stripe/PayPal. We verify server-side; never trust the redirect."""
    payment = get_object_or_404(Payment, reference=reference)
    verify_payment(payment)
    return redirect("payments:status", reference=reference)


@csrf_exempt
@require_POST
def webhook(request, gateway):
    if gateway not in ("mpesa", "stripe", "paypal"):
        raise Http404
    try:
        outcome = process_webhook(gateway, request)
    except (ValueError, json.JSONDecodeError):
        return HttpResponse(status=400)
    if gateway == "mpesa":
        return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})
    return JsonResponse({"received": True, "outcome": outcome})


@csrf_exempt
@require_POST
def mpesa_c2b_validation(request):
    """Paybill/Till validation URL: accept only references that match a pending payment."""
    data = json.loads(request.body or b"{}")
    ref = (data.get("BillRefNumber") or "").strip().upper()
    ok = not ref or Payment.objects.filter(gateway="mpesa", reference__iexact=ref, status__in=["pending", "initiated"]).exists()
    return JsonResponse({"ResultCode": "0" if ok else "C2B00012", "ResultDesc": "Accepted" if ok else "Rejected"})


@csrf_exempt
@require_POST
def mpesa_b2c_result(request):
    from apps.finance.models import Withdrawal
    from apps.finance.services import mark_withdrawal_paid

    data = json.loads(request.body or b"{}")
    res = data.get("Result", {})
    w = Withdrawal.objects.filter(provider_reference=res.get("ConversationID")).first()
    if w:
        if int(res.get("ResultCode", 1)) == 0:
            mark_withdrawal_paid(w, None, res.get("TransactionID", ""))
        else:
            w.status = Withdrawal.Status.FAILED
            w.notes = res.get("ResultDesc", "")
            w.save(update_fields=["status", "notes"])
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})
