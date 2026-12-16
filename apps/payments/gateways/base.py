from dataclasses import dataclass, field


class GatewayError(Exception):
    pass


@dataclass
class InitResult:
    """Outcome of starting a payment.

    kind:
      - "redirect": send the customer to `redirect_url` (Stripe Checkout, PayPal approval)
      - "wait":     poll for an async confirmation (M-Pesa STK push)
      - "instructions": show offline instructions (bank transfer, Paybill/Till)
      - "complete": payment already confirmed (sandbox)
    """

    kind: str
    redirect_url: str = ""
    message: str = ""
    instructions: dict = field(default_factory=dict)


@dataclass
class VerifyResult:
    status: str  # succeeded | failed | pending
    receipt: str = ""
    amount: object = None
    currency: str = ""
    reason: str = ""
    raw: dict = field(default_factory=dict)


class BaseGateway:
    code = ""
    supports_refunds = False
    supports_payouts = False

    def initiate(self, payment, request, **kwargs) -> InitResult:
        raise NotImplementedError

    def verify(self, payment) -> VerifyResult:
        """Query the provider directly. Never trust redirects alone."""
        return VerifyResult(status="pending")

    def parse_webhook(self, request):
        """Return (event_id, event_type, payload, signature_valid)."""
        raise NotImplementedError

    def handle_webhook(self, event):
        """Return (payment, VerifyResult) or (None, None) if not applicable."""
        raise NotImplementedError

    def refund(self, payment, amount, reason=""):
        raise GatewayError(f"{self.code} does not support automated refunds; process manually.")

    def payout(self, withdrawal):
        raise GatewayError(f"{self.code} does not support automated payouts.")
