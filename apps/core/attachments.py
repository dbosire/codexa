"""Permission-checked delivery of private attachments (tickets, messages, dispute evidence).

Files live in the `protected` storage (never under /media/), so the only way to fetch one
is through this view, which re-checks who is asking every time.
"""
import mimetypes
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponseRedirect

INLINE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf"}


def _ticket_message(user, pk):
    from apps.support.models import TicketMessage

    m = TicketMessage.objects.select_related("ticket__vendor").filter(pk=pk).first()
    if not m:
        return None
    t = m.ticket
    if user.is_staff:
        return m.attachment
    if t.customer_id == user.pk:
        return None if m.is_internal else m.attachment
    if t.vendor and t.vendor.user_id == user.pk:
        return m.attachment
    return None


def _message(user, pk):
    from apps.messaging.models import Message

    m = Message.objects.select_related("conversation").filter(pk=pk).first()
    if not m:
        return None
    if m.conversation.participants.filter(user=user).exists():
        return m.attachment
    # Moderators may only open conversations that a participant reported.
    if user.is_staff and (user.is_superuser or m.conversation.is_reported):
        return m.attachment
    return None


def _dispute(user, pk):
    from apps.support.models import Dispute

    d = Dispute.objects.select_related("order_item__vendor").filter(pk=pk).first()
    if not d:
        return None
    if user.is_staff or d.customer_id == user.pk or d.order_item.vendor.user_id == user.pk:
        return d.evidence
    return None


def _kyc(user, pk):
    """Vendor verification documents: the vendor who uploaded them, or staff allowed to view them."""
    from apps.vendors.models import VendorDocument

    d = VendorDocument.objects.select_related("vendor").filter(pk=pk).first()
    if not d:
        return None
    if d.vendor.user_id == user.pk:
        return d.file
    if user.is_staff and (user.is_superuser or user.has_perm("vendors.view_vendordocument") or user.has_perm("vendors.change_vendorprofile")):
        return d.file
    return None


RESOLVERS = {"ticket": _ticket_message, "message": _message, "dispute": _dispute, "kyc": _kyc}


@login_required
def attachment(request, kind, pk):
    resolver = RESOLVERS.get(kind)
    f = resolver(request.user, pk) if resolver else None
    if not f:
        raise Http404  # also hides whether the object exists
    if kind == "kyc":  # identity documents: record every view
        from apps.core.utils import audit
        from apps.vendors.models import VendorDocument

        audit("kyc.document_viewed", request=request, target=VendorDocument.objects.get(pk=pk))
    name = os.path.basename(f.name)
    if settings.STORAGE_BACKEND == "s3":
        return HttpResponseRedirect(f.storage.url(f.name, parameters={"ResponseContentDisposition": f'attachment; filename="{name}"'}, expire=120))
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    resp = FileResponse(f.open("rb"), as_attachment=ctype not in INLINE_TYPES, filename=name, content_type=ctype)
    resp["Cache-Control"] = "private, no-store"
    resp["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    return resp
