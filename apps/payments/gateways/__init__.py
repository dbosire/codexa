from django.conf import settings
from django.utils.module_loading import import_string


def get_gateway(code):
    path = settings.PAYMENT_GATEWAYS.get(code)
    if not path:
        raise KeyError(f"Unknown payment gateway: {code}")
    return import_string(path)()


def available_gateways(currency=None):
    from apps.payments.models import PaymentGatewayConfig

    qs = PaymentGatewayConfig.objects.filter(is_active=True, code__in=settings.PAYMENT_GATEWAYS.keys())
    if not settings.DEBUG:
        qs = qs.exclude(code="sandbox")
    return list(qs)
