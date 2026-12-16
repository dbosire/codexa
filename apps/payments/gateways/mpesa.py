"""Safaricom M-Pesa (Daraja API): STK Push (Lipa na M-Pesa Online), Paybill/Till C2B and B2C payouts."""
import base64
import json
import logging
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .base import BaseGateway, GatewayError, InitResult, VerifyResult

log = logging.getLogger(__name__)

# Safaricom callback source IPs (verify against current Daraja documentation before go-live).
SAFARICOM_IPS = {
    "196.201.214.200", "196.201.214.206", "196.201.213.114", "196.201.214.207", "196.201.214.208",
    "196.201.213.44", "196.201.212.127", "196.201.212.138", "196.201.212.129", "196.201.212.136",
    "196.201.212.74", "196.201.212.69",
}


def normalise_msisdn(phone):
    p = "".join(ch for ch in str(phone) if ch.isdigit())
    if p.startswith("0") and len(p) == 10:
        p = "254" + p[1:]
    elif len(p) == 9 and p[0] in "17":
        p = "254" + p
    if not (p.startswith("254") and len(p) == 12):
        raise GatewayError("Enter a valid Safaricom number, e.g. 0712 345 678.")
    return p


class MpesaGateway(BaseGateway):
    code = "mpesa"
    supports_payouts = True

    def __init__(self):
        cfg = settings.MPESA
        self.cfg = cfg
        self.base = "https://sandbox.safaricom.co.ke" if cfg["ENV"] == "sandbox" else "https://api.safaricom.co.ke"

    # --- auth -------------------------------------------------------------
    def token(self):
        tok = cache.get("mpesa_token")
        if tok:
            return tok
        if not (self.cfg["CONSUMER_KEY"] and self.cfg["CONSUMER_SECRET"]):
            raise GatewayError("M-Pesa is not configured (missing consumer key/secret).")
        r = requests.get(
            f"{self.base}/oauth/v1/generate?grant_type=client_credentials",
            auth=(self.cfg["CONSUMER_KEY"], self.cfg["CONSUMER_SECRET"]),
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
        cache.set("mpesa_token", data["access_token"], int(data.get("expires_in", 3599)) - 60)
        return data["access_token"]

    def _password(self, ts):
        raw = f"{self.cfg['SHORTCODE']}{self.cfg['PASSKEY']}{ts}"
        return base64.b64encode(raw.encode()).decode()

    def _post(self, path, payload):
        r = requests.post(f"{self.base}{path}", json=payload, headers={"Authorization": f"Bearer {self.token()}"}, timeout=30)
        try:
            data = r.json()
        except ValueError:
            data = {"raw": r.text}
        if r.status_code >= 400:
            raise GatewayError(data.get("errorMessage") or data.get("ResponseDescription") or f"M-Pesa error {r.status_code}")
        return data

    # --- STK push ---------------------------------------------------------
    def initiate(self, payment, request, phone=None, mode="stk_push", **kwargs):
        if payment.currency != "KES":
            raise GatewayError("M-Pesa payments must be in KES.")
        amount = int(Decimal(payment.amount).to_integral_value(rounding="ROUND_CEILING"))
        if mode in ("paybill", "till"):
            payment.method_detail = mode
            payment.status = payment.Status.PENDING
            payment.save(update_fields=["method_detail", "status"])
            business = self.cfg["TILL_NUMBER"] if mode == "till" else self.cfg["SHORTCODE"]
            return InitResult(
                kind="instructions",
                instructions={
                    "mode": mode,
                    "business_number": business,
                    "account_number": payment.reference,
                    "amount": amount,
                    "steps": [
                        "Open M-Pesa on your phone and select Lipa na M-Pesa.",
                        f"Choose {'Buy Goods and Services' if mode == 'till' else 'Pay Bill'} and enter {business}.",
                        *( [f"Enter account number {payment.reference}."] if mode == "paybill" else [] ),
                        f"Enter amount KES {amount:,} and your M-Pesa PIN.",
                        "Your downloads unlock automatically once we receive confirmation.",
                    ],
                },
            )
        msisdn = normalise_msisdn(phone or payment.phone)
        ts = timezone.localtime().strftime("%Y%m%d%H%M%S")
        payload = {
            "BusinessShortCode": self.cfg["SHORTCODE"],
            "Password": self._password(ts),
            "Timestamp": ts,
            "TransactionType": "CustomerPayBillOnline" if not self.cfg["TILL_NUMBER"] else "CustomerBuyGoodsOnline",
            "Amount": amount,
            "PartyA": msisdn,
            "PartyB": self.cfg["TILL_NUMBER"] or self.cfg["SHORTCODE"],
            "PhoneNumber": msisdn,
            "CallBackURL": self.cfg["CALLBACK_URL"] or f"{settings.SITE_URL}/payments/webhooks/mpesa/",
            "AccountReference": payment.reference[:12],
            "TransactionDesc": "Codexa order",
        }
        data = self._post("/mpesa/stkpush/v1/processrequest", payload)
        if str(data.get("ResponseCode")) != "0":
            raise GatewayError(data.get("CustomerMessage") or "Could not start M-Pesa payment.")
        payment.phone = msisdn
        payment.method_detail = "stk_push"
        payment.provider_reference = data["CheckoutRequestID"]
        payment.status = payment.Status.PENDING
        payment.raw = {"init": data}
        payment.save(update_fields=["phone", "method_detail", "provider_reference", "status", "raw"])
        return InitResult(kind="wait", message="Check your phone and enter your M-Pesa PIN to complete payment.")

    def verify(self, payment):
        if not payment.provider_reference:
            return VerifyResult(status="pending")
        ts = timezone.localtime().strftime("%Y%m%d%H%M%S")
        try:
            data = self._post(
                "/mpesa/stkpushquery/v1/query",
                {"BusinessShortCode": self.cfg["SHORTCODE"], "Password": self._password(ts), "Timestamp": ts, "CheckoutRequestID": payment.provider_reference},
            )
        except GatewayError as e:
            # "The transaction is being processed" is returned as an error while pending.
            return VerifyResult(status="pending", reason=str(e))
        code = str(data.get("ResultCode", ""))
        if code == "0":
            return VerifyResult(status="succeeded", raw=data)
        if code in ("1032", "1037", "1", "2001", "1001", "1019", "1025", "9999"):
            return VerifyResult(status="failed", reason=data.get("ResultDesc", "Payment not completed"), raw=data)
        return VerifyResult(status="pending", raw=data)

    # --- webhooks ---------------------------------------------------------
    def parse_webhook(self, request):
        payload = json.loads(request.body or b"{}")
        ip = request.META.get("HTTP_X_FORWARDED_FOR", request.META.get("REMOTE_ADDR", "")).split(",")[0].strip()
        sig_ok = self.cfg["ENV"] == "sandbox" or ip in SAFARICOM_IPS
        if "Body" in payload:  # STK callback
            cb = payload["Body"]["stkCallback"]
            return cb["CheckoutRequestID"], "stk_callback", payload, sig_ok
        # C2B confirmation (Paybill / Till)
        return payload.get("TransID", ""), "c2b_confirmation", payload, sig_ok

    def handle_webhook(self, event):
        from apps.payments.models import Payment

        p = event.payload
        if event.event_type == "stk_callback":
            cb = p["Body"]["stkCallback"]
            payment = Payment.objects.filter(gateway="mpesa", provider_reference=cb["CheckoutRequestID"]).first()
            if not payment:
                return None, None
            if int(cb.get("ResultCode", 1)) != 0:
                return payment, VerifyResult(status="failed", reason=cb.get("ResultDesc", "Cancelled"), raw=p)
            items = {i["Name"]: i.get("Value") for i in cb.get("CallbackMetadata", {}).get("Item", [])}
            return payment, VerifyResult(status="succeeded", receipt=items.get("MpesaReceiptNumber", ""), amount=Decimal(str(items.get("Amount", 0))), currency="KES", raw=p)
        # C2B: BillRefNumber carries our payment reference
        ref = (p.get("BillRefNumber") or "").strip().upper()
        payment = Payment.objects.filter(gateway="mpesa", reference__iexact=ref).first()
        if not payment:
            return None, None
        return payment, VerifyResult(status="succeeded", receipt=p.get("TransID", ""), amount=Decimal(str(p.get("TransAmount", 0))), currency="KES", raw=p)

    # --- B2C payouts --------------------------------------------------------
    def payout(self, withdrawal):
        msisdn = normalise_msisdn(withdrawal.destination.get("mpesa_phone", ""))
        payload = {
            "InitiatorName": self.cfg["B2C_INITIATOR"],
            "SecurityCredential": self.cfg["B2C_SECURITY_CREDENTIAL"],
            "CommandID": "BusinessPayment",
            "Amount": int(withdrawal.amount_payout),
            "PartyA": self.cfg["SHORTCODE"],
            "PartyB": msisdn,
            "Remarks": f"Codexa payout {withdrawal.reference}",
            "QueueTimeOutURL": f"{settings.SITE_URL}/payments/webhooks/mpesa-b2c/",
            "ResultURL": f"{settings.SITE_URL}/payments/webhooks/mpesa-b2c/",
            "Occasion": withdrawal.reference,
        }
        data = self._post("/mpesa/b2c/v3/paymentrequest", payload)
        return data.get("ConversationID", "")
