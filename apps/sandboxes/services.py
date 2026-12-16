"""Provision and tear down temporary demo environments.

Webhook provider contract (vendor implements on their infrastructure):

  POST <endpoint_url>
  X-Codexa-Signature: t=<ts>,v1=<HMAC-SHA256(secret, "<ts>.<body>")>
  {"action": "create", "session_id": "...", "product_id": 42, "ttl_minutes": 60, "buyer_ref": "<opaque hash>"}
  → 200 {"url": "https://demo-123.vendor.dev", "username": "demo", "password": "…", "reference": "inst-123"}

  {"action": "destroy", "session_id": "...", "reference": "inst-123"}  → any 2xx

Buyers are identified only by an opaque hash - no personal data is sent to vendors.
"""
import hashlib
import json
import time
from datetime import timedelta

import requests
from django.conf import settings
from django.db.models import F
from django.utils import timezone

from apps.api.webhooks import UnsafeURL, check_url_safe, sign
from apps.core.utils import client_ip

from .models import SandboxConfig, SandboxSession


class SandboxError(Exception):
    pass


def _post(config, payload, timeout=30):
    check_url_safe(config.endpoint_url)
    body = json.dumps(payload, separators=(",", ":")).encode()
    ts = str(int(time.time()))
    r = requests.post(config.endpoint_url, data=body, timeout=timeout, allow_redirects=False, headers={
        "Content-Type": "application/json", "User-Agent": "Codexa-Sandbox/1.0",
        "X-Codexa-Signature": f"t={ts},v1={sign(config.secret, ts, body)}"})
    r.raise_for_status()
    return r.json() if r.content else {}


def launch(product, user, request=None):
    config = getattr(product, "sandbox", None)
    if not config or not config.is_enabled:
        raise SandboxError("Live sandbox demos aren't available for this item.")
    existing = SandboxSession.objects.filter(config=config, user=user, status="ready", expires_at__gt=timezone.now()).first()
    if existing:
        return existing
    since = timezone.now() - timedelta(days=1)
    if SandboxSession.objects.filter(user=user, created_at__gte=since).exclude(status="failed").count() >= settings.SANDBOX_DAILY_LIMIT_PER_USER:
        raise SandboxError(f"You can launch {settings.SANDBOX_DAILY_LIMIT_PER_USER} sandboxes per day. Try again tomorrow.")
    if config.active_sessions().count() >= config.max_concurrent:
        raise SandboxError("All demo sandboxes for this item are busy right now. Please try again in a few minutes.")
    ttl = max(15, min(config.ttl_minutes, 240))
    s = SandboxSession.objects.create(config=config, user=user, expires_at=timezone.now() + timedelta(minutes=ttl), ip_address=client_ip(request))
    try:
        if config.provider == SandboxConfig.Provider.SHARED:
            s.url, s.username, s.password = config.shared_url, config.shared_username, config.shared_password
        else:
            buyer_ref = hashlib.sha256(f"{settings.SECRET_KEY}:{user.pk}".encode()).hexdigest()[:24]
            data = _post(config, {"action": "create", "session_id": str(s.uid), "product_id": product.pk, "ttl_minutes": ttl, "buyer_ref": buyer_ref})
            url = str(data.get("url", ""))
            if not url.startswith("https://") and not settings.DEBUG:
                raise SandboxError("The vendor's sandbox did not return a secure URL.")
            s.url, s.username, s.password = url[:500], str(data.get("username", ""))[:120], str(data.get("password", ""))[:200]
            s.provider_ref = str(data.get("reference", ""))[:120]
        if not s.url:
            raise SandboxError("The sandbox did not return a URL.")
        s.status = SandboxSession.Status.READY
        s.save()
        SandboxConfig.objects.filter(pk=config.pk).update(launches=F("launches") + 1)
        return s
    except (requests.RequestException, ValueError, UnsafeURL, SandboxError) as e:
        s.status, s.error = SandboxSession.Status.FAILED, str(e)[:255]
        s.save(update_fields=["status", "error"])
        raise SandboxError("We couldn't start a sandbox right now. The author has been notified.") from e


def destroy(session, status=SandboxSession.Status.EXPIRED):
    config = session.config
    if config.provider == SandboxConfig.Provider.WEBHOOK and session.provider_ref and config.endpoint_url:
        try:
            _post(config, {"action": "destroy", "session_id": str(session.uid), "reference": session.provider_ref}, timeout=15)
        except (requests.RequestException, ValueError, UnsafeURL):
            pass  # vendor instances should also self-expire after ttl_minutes
    session.status = status
    session.password = ""  # don't keep temporary credentials
    session.save(update_fields=["status", "password"])
