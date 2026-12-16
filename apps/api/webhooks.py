"""Outbound webhooks: signed JSON POSTs to vendor/integrator endpoints with retries.

Signature header (verify on your server):
    X-Codexa-Signature: t=<unix ts>,v1=<hex HMAC-SHA256(secret, "<ts>.<raw body>")>
Reject requests older than 5 minutes and compare signatures in constant time.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
from datetime import timedelta
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

log = logging.getLogger(__name__)
TIMEOUT = 10


class UnsafeURL(ValueError):
    pass


def check_url_safe(url):
    """Block SSRF: https only in production, and never deliver to private/loopback/link-local networks."""
    p = urlparse(url)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise UnsafeURL("Webhook URL must be an absolute http(s) URL.")
    if settings.DEBUG:
        return
    if p.scheme != "https":
        raise UnsafeURL("Webhook URLs must use HTTPS.")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise UnsafeURL(f"Cannot resolve {p.hostname}.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise UnsafeURL("Webhook URL resolves to a private network address.")


def sign(secret, ts, body):
    return hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def emit(event, user, data):
    """Queue `event` for every active endpoint of `user` subscribed to it. Safe inside transactions."""
    from .models import WebhookDelivery, WebhookEndpoint

    if user is None:
        return []
    endpoints = [e for e in WebhookEndpoint.objects.filter(user=user, is_active=True) if e.subscribed_to(event)]
    if not endpoints:
        return []
    data = json.loads(json.dumps(data, default=str))  # datetimes/Decimals → JSON-safe strings
    deliveries = []
    for ep in endpoints:
        d = WebhookDelivery.objects.create(endpoint=ep, event=event, payload={}, next_attempt_at=timezone.now())
        d.payload = {"id": str(d.uid), "event": event, "created": int(time.time()), "api_version": "v1", "data": data}
        d.save(update_fields=["payload"])
        deliveries.append(d)
    if deliveries:
        from .tasks import deliver_webhook

        ids = [d.pk for d in deliveries]
        transaction.on_commit(lambda: [deliver_webhook.delay(i) for i in ids])
    return deliveries


def deliver(delivery):
    from .models import WebhookDelivery

    ep = delivery.endpoint
    if delivery.delivered or not ep.is_active:
        return delivery
    body = json.dumps(delivery.payload, separators=(",", ":"), default=str).encode()
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Codexa-Webhooks/1.0",
        "X-Codexa-Event": delivery.event,
        "X-Codexa-Delivery": str(delivery.uid),
        "X-Codexa-Signature": f"t={ts},v1={sign(ep.secret, ts, body)}",
    }
    delivery.attempts += 1
    try:
        check_url_safe(ep.url)
        r = requests.post(ep.url, data=body, headers=headers, timeout=TIMEOUT, allow_redirects=False)
        delivery.status_code = r.status_code
        delivery.response = r.text[:2000]
        ok = 200 <= r.status_code < 300
    except UnsafeURL as e:
        delivery.response = str(e)
        ok = False
        ep.is_active = False
        ep.disabled_reason = str(e)
    except requests.RequestException as e:
        delivery.response = f"{type(e).__name__}: {e}"[:2000]
        ok = False
    if ok:
        delivery.delivered = True
        delivery.next_attempt_at = None
        ep.failures = 0
    else:
        ep.failures += 1
        schedule = WebhookDelivery.RETRY_SCHEDULE
        delivery.next_attempt_at = timezone.now() + timedelta(seconds=schedule[delivery.attempts - 1]) if delivery.attempts <= len(schedule) else None
        if ep.failures >= ep.DISABLE_AFTER_FAILURES and ep.is_active:
            ep.is_active = False
            ep.disabled_reason = f"Disabled after {ep.failures} consecutive failures"
            from apps.messaging.services import notify

            notify(ep.user, "webhook_disabled", {"endpoint": ep}, url="/accounts/settings/api/")
    delivery.save()
    ep.save(update_fields=["failures", "is_active", "disabled_reason", "updated_at"])
    return delivery


# --- Payload builders -------------------------------------------------------
def sale_payload(item):
    lic = item.renews_licence if item.renews_licence_id else getattr(item, "licence", None)
    return {
        "type": "support_renewal" if item.renews_licence_id else "licence",
        "support": {"months_purchased": item.support_months, "amount": str(item.support_amount),
                    "supported_until": lic.supported_until if lic else None},
        "order": item.order.number, "paid_at": item.order.paid_at, "buyer_country": item.order.country,
        "product": {"id": item.product_id, "title": item.product_title},
        "licence": {"type": item.licence_type.name, "purchase_code": str(lic.purchase_code) if lic else None, "seats": item.quantity},
        "amounts": {"currency": "USD", "net": str(item.net_amount), "commission": str(item.commission_amount), "earning": str(item.vendor_earning)},
    }


def licence_payload(lic, **extra):
    return {"purchase_code": str(lic.purchase_code), "status": lic.status, "product": {"id": lic.product_id, "title": lic.product.title}, "licence_type": lic.licence_type.name, **extra}
