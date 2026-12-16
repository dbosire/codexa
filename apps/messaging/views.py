from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core.validators import get_attachment
from apps.vendors.models import VendorProfile

from .models import Conversation, Message, Notification, Participant
from .services import notify, start_conversation


@login_required
def inbox(request):
    parts = Participant.objects.filter(user=request.user, archived=False).select_related("conversation", "conversation__product").order_by("-conversation__last_message_at")
    return render(request, "messaging/inbox.html", {"participants": parts})


@login_required
def conversation(request, pk):
    part = get_object_or_404(Participant, conversation_id=pk, user=request.user)
    conv = part.conversation
    if request.method == "POST":
        action = request.POST.get("action", "send")
        if action == "report":
            conv.is_reported = True
            conv.report_reason = request.POST.get("reason", "")[:255]
            conv.save(update_fields=["is_reported", "report_reason"])
            messages.success(request, "Conversation reported to moderators.")
        elif action == "archive":
            part.archived = True
            part.save(update_fields=["archived"])
            return redirect("messaging:inbox")
        else:
            body = (request.POST.get("body") or "").strip()
            attachment, att_error = get_attachment(request)
            if att_error:
                messages.error(request, att_error)
            elif body or attachment:
                msg = Message.objects.create(conversation=conv, sender=request.user, body=body, attachment=attachment)
                conv.last_message_at = timezone.now()
                conv.save(update_fields=["last_message_at"])
                for other in conv.other_participants(request.user):
                    notify(other, "new_message", {"conversation": conv, "message": msg}, url=f"/account/messages/{conv.pk}/")
        return redirect("messaging:conversation", pk=pk)
    part.last_read_at = timezone.now()
    part.save(update_fields=["last_read_at"])
    return render(request, "messaging/conversation.html", {"conversation": conv, "messages_list": conv.messages.select_related("sender"), "others": conv.other_participants(request.user)})


@login_required
def contact_vendor(request, slug):
    vendor = get_object_or_404(VendorProfile, slug=slug, status="approved")
    product = Product.objects.filter(pk=request.GET.get("product") or request.POST.get("product"), vendor=vendor).first()
    if vendor.user_id == request.user.pk:
        raise Http404
    if request.method == "POST":
        body = (request.POST.get("body") or "").strip()
        subject = (request.POST.get("subject") or (f"Question about {product.title}" if product else f"Message to {vendor.store_name}")).strip()
        attachment, att_error = get_attachment(request)
        if att_error:
            messages.error(request, att_error)
        elif body:
            conv = start_conversation(request.user, vendor.user, subject, body, product=product, attachment=attachment)
            messages.success(request, "Message sent.")
            return redirect("messaging:conversation", pk=conv.pk)
        else:
            messages.error(request, "Please write a message.")
    return render(request, "messaging/contact.html", {"vendor": vendor, "product": product})


@login_required
def notifications(request):
    qs = request.user.notifications.all()[:100]
    return render(request, "messaging/notifications.html", {"notifications": qs})


@login_required
@require_POST
def mark_read(request):
    qs = request.user.notifications.filter(is_read=False)
    if pk := request.POST.get("id"):
        qs = qs.filter(pk=pk)
    qs.update(is_read=True)
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"ok": True})
    return redirect(request.POST.get("next") or "messaging:notifications")


@login_required
def open_notification(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    n.is_read = True
    n.save(update_fields=["is_read"])
    return redirect(n.url or "messaging:notifications")
