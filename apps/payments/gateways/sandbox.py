from .base import BaseGateway, InitResult, VerifyResult


class SandboxGateway(BaseGateway):
    """Development-only gateway that confirms instantly. Disabled automatically when DEBUG=False."""

    code = "sandbox"
    supports_refunds = True

    def initiate(self, payment, request, **kwargs):
        payment.provider_reference = f"SBX-{payment.reference}"
        payment.save(update_fields=["provider_reference"])
        return InitResult(kind="complete")

    def verify(self, payment):
        return VerifyResult(status="succeeded", receipt=f"SBXR-{payment.reference}", amount=payment.amount, currency=payment.currency)

    def refund(self, payment, amount, reason=""):
        return f"SBX-RF-{payment.reference}"
