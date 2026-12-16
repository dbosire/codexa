"""PayPal Orders v2 (create → approve → capture)."""
import json
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.urls import reverse

from .base import BaseGateway, GatewayError, InitResult, VerifyResult


class PayPalGateway(BaseGateway):
    code = "paypal"
    supports_refunds = True

    def __init__(self):
        self.cfg = settings.PAYPAL
        self.base = "https://api-m.sandbox.paypal.com" if self.cfg["ENV"] == "sandbox" else "https://api-m.paypal.com"

    def token(self):
        tok = cache.get("paypal_token")
        if tok:
            return tok
        if not self.cfg["CLIENT_ID"]:
            raise GatewayError("PayPal is not configured.")
        r = requests.post(f"{self.base}/v1/oauth2/token", data={"grant_type": "client_credentials"}, auth=(self.cfg["CLIENT_ID"], self.cfg["CLIENT_SECRET"]), timeout=20)
        r.raise_for_status()
        d = r.json()
        cache.set("paypal_token", d["access_token"], int(d["expires_in"]) - 60)
        return d["access_token"]

    def _req(self, method, path, payload=None, headers=None):
        h = {"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json", **(headers or {})}
        r = requests.request(method, f"{self.base}{path}", json=payload, headers=h, timeout=30)
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            raise GatewayError(data.get("message", f"PayPal error {r.status_code}"))
        return data

    def initiate(self, payment, request, **kwargs):
        ret = request.build_absolute_uri(reverse("payments:return", args=[payment.reference]))
        data = self._req(
            "POST", "/v2/checkout/orders",
            {
                "intent": "CAPTURE",
                "purchase_units": [{"reference_id": payment.reference, "custom_id": payment.reference, "amount": {"currency_code": payment.currency, "value": f"{payment.amount:.2f}"}}],
                "application_context": {"brand_name": "Codexa", "user_action": "PAY_NOW", "return_url": ret, "cancel_url": request.build_absolute_uri(reverse("orders:checkout"))},
            },
            headers={"PayPal-Request-Id": payment.reference},
        )
        approve = next(link["href"] for link in data["links"] if link["rel"] in ("approve", "payer-action"))
        payment.provider_reference = data["id"]
        payment.redirect_url = approve
        payment.status = payment.Status.PENDING
        payment.save(update_fields=["provider_reference", "redirect_url", "status"])
        return InitResult(kind="redirect", redirect_url=approve)

    def verify(self, payment):
        data = self._req("GET", f"/v2/checkout/orders/{payment.provider_reference}")
        if data["status"] == "APPROVED":
            data = self._req("POST", f"/v2/checkout/orders/{payment.provider_reference}/capture", {}, headers={"PayPal-Request-Id": f"cap-{payment.reference}"})
        if data["status"] == "COMPLETED":
            cap = data["purchase_units"][0]["payments"]["captures"][0]
            return VerifyResult(status="succeeded", receipt=cap["id"], amount=Decimal(cap["amount"]["value"]), currency=cap["amount"]["currency_code"], raw=data)
        if data["status"] in ("VOIDED",):
            return VerifyResult(status="failed", reason="PayPal order voided", raw=data)
        return VerifyResult(status="pending", raw=data)

    def parse_webhook(self, request):
        event = json.loads(request.body or b"{}")
        headers = {k: request.META.get(f"HTTP_{k.upper().replace('-', '_')}", "") for k in ("PAYPAL-AUTH-ALGO", "PAYPAL-CERT-URL", "PAYPAL-TRANSMISSION-ID", "PAYPAL-TRANSMISSION-SIG", "PAYPAL-TRANSMISSION-TIME")}
        valid = False
        webhook_id = self.cfg.get("WEBHOOK_ID") or ""
        if webhook_id:
            try:
                res = self._req("POST", "/v1/notifications/verify-webhook-signature", {
                    "auth_algo": headers["PAYPAL-AUTH-ALGO"], "cert_url": headers["PAYPAL-CERT-URL"],
                    "transmission_id": headers["PAYPAL-TRANSMISSION-ID"], "transmission_sig": headers["PAYPAL-TRANSMISSION-SIG"],
                    "transmission_time": headers["PAYPAL-TRANSMISSION-TIME"], "webhook_id": webhook_id, "webhook_event": event,
                })
                valid = res.get("verification_status") == "SUCCESS"
            except GatewayError:
                valid = False
        return event.get("id", ""), event.get("event_type", ""), event, valid

    def handle_webhook(self, event):
        from apps.payments.models import Payment

        res = event.payload.get("resource", {})
        if event.event_type == "PAYMENT.CAPTURE.COMPLETED":
            ref = res.get("custom_id")
            payment = Payment.objects.filter(gateway="paypal", reference=ref).first()
            if payment:
                return payment, VerifyResult(status="succeeded", receipt=res["id"], amount=Decimal(res["amount"]["value"]), currency=res["amount"]["currency_code"], raw=res)
        if event.event_type in ("PAYMENT.CAPTURE.REVERSED", "CUSTOMER.DISPUTE.CREATED"):
            payment = Payment.objects.filter(gateway="paypal", provider_receipt=res.get("id")).first()
            if payment:
                return payment, VerifyResult(status="reversed", raw=res)
        return None, None

    def refund(self, payment, amount, reason=""):
        d = self._req("POST", f"/v2/payments/captures/{payment.provider_receipt}/refund", {"amount": {"value": f"{amount:.2f}", "currency_code": payment.currency}, "note_to_payer": reason[:255]})
        return d["id"]
