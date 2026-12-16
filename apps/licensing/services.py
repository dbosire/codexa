"""Licence verification & activation used by the public API and dashboards."""
import re
import uuid

from django.db import transaction
from django.utils import timezone

from .models import Licence, LicenceActivation, LicenceEvent


def normalise_domain(domain):
    d = (domain or "").strip().lower()
    d = re.sub(r"^https?://", "", d).split("/")[0].split(":")[0]
    return d[4:] if d.startswith("www.") else d


def find_licence(code):
    code = (code or "").strip()
    if not code:
        return None
    qs = Licence.objects.select_related("product", "licence_type", "product__vendor")
    try:
        return qs.get(purchase_code=uuid.UUID(code))
    except (ValueError, Licence.DoesNotExist):
        return qs.filter(key__iexact=code).first()


def serialise(lic):
    return {
        "valid": lic.is_valid,
        "status": lic.status,
        "licence_key": lic.key,
        "purchase_code": str(lic.purchase_code),
        "product": {"id": lic.product_id, "title": lic.product.title, "slug": lic.product.slug},
        "licence_type": lic.licence_type.name,
        "buyer": lic.buyer_email.split("@")[0][:3] + "***",
        "purchased_at": lic.created_at.isoformat(),
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
        "supported_until": lic.supported_until.isoformat() if lic.supported_until else None,
        "support_active": lic.support_active,
        "activations": {"used": lic.active_activations().count(), "max": lic.max_activations or None},
    }


def verify(code, *, vendor=None, domain="", ip=None):
    lic = find_licence(code)
    if not lic or (vendor and lic.product.vendor_id != vendor.pk):
        return {"valid": False, "error": "licence_not_found"}, 404
    payload = serialise(lic)
    if domain:
        d = normalise_domain(domain)
        act = lic.active_activations().filter(domain=d).first()
        payload["domain_activated"] = bool(act)
        if act:
            act.last_verified_at = timezone.now()
            act.save(update_fields=["last_verified_at"])
    lic.log(LicenceEvent.Kind.VERIFIED if lic.is_valid else LicenceEvent.Kind.VERIFY_FAILED, ip=ip, data={"domain": domain})
    return payload, 200


@transaction.atomic
def activate(code, *, domain="", instance_id="", ip=None, vendor=None):
    lic = find_licence(code)
    if not lic or (vendor and lic.product.vendor_id != vendor.pk):
        return {"activated": False, "error": "licence_not_found"}, 404
    lic = Licence.objects.select_for_update().get(pk=lic.pk)
    if not lic.is_valid:
        return {"activated": False, "error": f"licence_{lic.status}"}, 403
    d = normalise_domain(domain)
    existing = lic.active_activations().filter(domain=d, instance_id=instance_id).first()
    if existing:
        return {"activated": True, "activation_id": existing.pk, "already_active": True, **serialise(lic)}, 200
    if not lic.can_activate():
        return {"activated": False, "error": "activation_limit_reached", **serialise(lic)}, 409
    act = LicenceActivation.objects.create(licence=lic, domain=d, instance_id=instance_id, ip_address=ip)
    lic.log(LicenceEvent.Kind.ACTIVATED, ip=ip, data={"domain": d, "instance_id": instance_id})
    from apps.api.webhooks import emit, licence_payload

    emit("licence.activated", lic.product.vendor.user, licence_payload(lic, domain=d, instance_id=instance_id, activations_used=lic.active_activations().count()))
    return {"activated": True, "activation_id": act.pk, **serialise(lic)}, 201


@transaction.atomic
def deactivate(code, *, domain="", instance_id="", activation_id=None, ip=None, actor=None):
    lic = find_licence(code)
    if not lic:
        return {"deactivated": False, "error": "licence_not_found"}, 404
    qs = lic.active_activations()
    if activation_id:
        qs = qs.filter(pk=activation_id)
    else:
        qs = qs.filter(domain=normalise_domain(domain), instance_id=instance_id)
    n = 0
    for act in qs:
        act.is_active = False
        act.deactivated_at = timezone.now()
        act.save(update_fields=["is_active", "deactivated_at"])
        n += 1
    lic.log(LicenceEvent.Kind.DEACTIVATED, ip=ip, actor=actor, data={"domain": domain, "count": n})
    return {"deactivated": n > 0, "count": n}, 200
