"""Stripe Checkout (Visa, Mastercard, Apple/Google Pay) via the REST API - no SDK dependency."""
import hashlib
import hmac
import json
import time
from decimal import Decimal

import requests
from django.conf import settings
from django.urls import reverse

from .base import BaseGateway, GatewayError, InitResult, VerifyResult

ZERO_DECIMAL = {"JPY", "KRW", "UGX", "RWF", "XAF", "XOF", "VND", "CLP"}


def to_minor(amount, currency):
    return int(Decimal(amount) * (1 if currency.upper() in ZERO_DECIMAL else 100))


class StripeGateway(BaseGateway):
    code = "stripe"
    supports_refunds = True
    api = "https://api.stripe.com/v1"

    def _req(self, method, path, data=None):
        if not settings.STRIPE_SECRET_KEY:
            raise GatewayError("Stripe is not configured.")
        r = requests.request(method, f"{self.api}{path}", data=data, auth=(settings.STRIPE_SECRET_KEY, ""), timeout=30)
        body = r.json()
        if r.status_code >= 400:
            raise GatewayError(body.get("error", {}).get("message", "Stripe error"))
        return body

    def initiate(self, payment, request, **kwargs):
        success = request.build_absolute_uri(reverse("payments:return", args=[payment.reference]))
        cancel = request.build_absolute_uri(reverse("orders:checkout" if payment.order_id else "marketing:plans"))
        data = {
            "mode": "payment",
            "success_url": success + "?session_id={CHECKOUT_SESSION_ID}",
            "cancel_url": cancel,
            "client_reference_id": payment.reference,
            "customer_email": payment.order.email if payment.order else (payment.user.email if payment.user else ""),
            "metadata[payment_reference]": payment.reference,
            "line_items[0][quantity]": 1,
            "line_items[0][price_data][currency]": payment.currency.lower(),
            "line_items[0][price_data][unit_amount]": to_minor(payment.amount, payment.currency),
            "line_items[0][price_data][product_data][name]": f"Codexa order {payment.order.number}" if payment.order else f"Codexa {payment.subscription.plan.name} membership",
            "payment_intent_data[metadata][payment_reference]": payment.reference,
        }
        if payment.subscription_id:
            # Save the card so later periods can be charged automatically (customer consents at checkout).
            data["customer_creation"] = "always"
            data["payment_intent_data[setup_future_usage]"] = "off_session"
            data["custom_text[submit][message]"] = "Your card will be saved and charged automatically each period until you cancel."
        session = self._req("POST", "/checkout/sessions", data)
        payment.provider_reference = session["id"]
        payment.redirect_url = session["url"]
        payment.status = payment.Status.PENDING
        payment.save(update_fields=["provider_reference", "redirect_url", "status"])
        return InitResult(kind="redirect", redirect_url=session["url"])

    def verify(self, payment):
        s = self._req("GET", f"/checkout/sessions/{payment.provider_reference}")
        if s.get("payment_status") == "paid":
            return VerifyResult(status="succeeded", receipt=s.get("payment_intent") or s["id"], amount=Decimal(s["amount_total"]) / 100, currency=s["currency"].upper(), raw=s)
        if s.get("status") == "expired":
            return VerifyResult(status="failed", reason="Checkout session expired", raw=s)
        return VerifyResult(status="pending", raw=s)

    def parse_webhook(self, request):
        sig_header = request.META.get("HTTP_STRIPE_SIGNATURE", "")
        payload = request.body
        valid = False
        try:
            parts = dict(p.split("=", 1) for p in sig_header.split(","))
            signed = f"{parts['t']}.".encode() + payload
            expected = hmac.new(settings.STRIPE_WEBHOOK_SECRET.encode(), signed, hashlib.sha256).hexdigest()
            valid = hmac.compare_digest(expected, parts.get("v1", "")) and abs(time.time() - int(parts["t"])) < 300
        except (KeyError, ValueError):
            valid = False
        event = json.loads(payload or b"{}")
        return event.get("id", ""), event.get("type", ""), event, valid

    def handle_webhook(self, event):
        from apps.payments.models import Payment

        obj = event.payload.get("data", {}).get("object", {})
        etype = event.event_type
        if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.async_payment_failed", "checkout.session.expired"):
            payment = Payment.objects.filter(gateway="stripe", provider_reference=obj.get("id")).first()
            if not payment:
                return None, None
            if etype in ("checkout.session.expired", "checkout.session.async_payment_failed"):
                return payment, VerifyResult(status="failed", reason=etype, raw=obj)
            if obj.get("payment_status") == "paid":
                return payment, VerifyResult(status="succeeded", receipt=obj.get("payment_intent") or obj["id"], amount=Decimal(obj["amount_total"]) / 100, currency=obj["currency"].upper(), raw=obj)
            return payment, VerifyResult(status="pending", raw=obj)
        if etype in ("charge.dispute.created", "charge.refunded"):
            payment = Payment.objects.filter(gateway="stripe", provider_receipt=obj.get("payment_intent")).first()
            if payment:
                return payment, VerifyResult(status="reversed" if etype == "charge.dispute.created" else "refunded", raw=obj)
        return None, None

    def saved_method_for(self, payment):
        """(customer_id, payment_method_id, 'Visa •••• 4242') for a succeeded checkout, if a card was saved."""
        if not payment.provider_receipt.startswith("pi_"):
            return None
        pi = self._req("GET", f"/payment_intents/{payment.provider_receipt}?expand[]=payment_method")
        pm = pi.get("payment_method") or {}
        if not (pi.get("customer") and pm.get("id")):
            return None
        card = pm.get("card") or {}
        return pi["customer"], pm["id"], f"{card.get('brand', 'card').title()} •••• {card.get('last4', '')}".strip()

    def charge_saved(self, payment, customer, payment_method):
        """Off-session charge for an automatic renewal."""
        try:
            pi = self._req("POST", "/payment_intents", {
                "amount": to_minor(payment.amount, payment.currency), "currency": payment.currency.lower(),
                "customer": customer, "payment_method": payment_method, "off_session": "true", "confirm": "true",
                "metadata[payment_reference]": payment.reference, "description": "Codexa membership renewal",
            })
        except GatewayError as e:  # card_declined, authentication_required, ...
            return VerifyResult(status="failed", reason=str(e))
        payment.provider_reference = pi["id"]
        payment.save(update_fields=["provider_reference"])
        if pi.get("status") == "succeeded":
            return VerifyResult(status="succeeded", receipt=pi["id"], amount=Decimal(pi["amount_received"]) / (1 if payment.currency.upper() in ZERO_DECIMAL else 100), currency=pi["currency"].upper(), raw=pi)
        return VerifyResult(status="failed", reason=f"Card needs authentication ({pi.get('status')}). Please renew manually.", raw=pi)

    def refund(self, payment, amount, reason=""):
        r = self._req("POST", "/refunds", {"payment_intent": payment.provider_receipt, "amount": to_minor(amount, payment.currency), "metadata[reason]": reason[:200]})
        return r["id"]
