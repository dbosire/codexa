from .base import BaseGateway, InitResult


class BankTransferGateway(BaseGateway):
    """Manual bank transfer: customer pays offline, finance team confirms in the admin."""

    code = "bank"

    def initiate(self, payment, request, **kwargs):
        from apps.payments.models import PaymentGatewayConfig

        cfg = PaymentGatewayConfig.objects.filter(code="bank").first()
        opts = cfg.options if cfg else {}
        payment.status = payment.Status.PENDING
        payment.method_detail = "bank_transfer"
        payment.save(update_fields=["status", "method_detail"])
        return InitResult(
            kind="instructions",
            instructions={
                "mode": "bank",
                "bank_name": opts.get("bank_name", "Configure in admin › Payment gateways › bank › options"),
                "account_name": opts.get("account_name", "Codexa Ltd"),
                "account_number": opts.get("account_number", "-"),
                "swift": opts.get("swift", ""),
                "reference": payment.reference,
                "amount": f"{payment.amount:,.2f} {payment.currency}",
                "steps": [
                    "Transfer the exact amount to the account above.",
                    f"Use {payment.reference} as the payment reference.",
                    "Downloads unlock once our finance team confirms receipt (usually 1–2 business days).",
                ],
            },
        )
