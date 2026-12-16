from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.cms.models import FAQ
from apps.core.validators import get_attachment
from apps.messaging.services import notify
from apps.orders.models import OrderItem

from .models import Dispute, KnowledgeBaseArticle, Ticket, TicketMessage


# Item support (the "support licence") covers these; bug reports are always accepted.
SUPPORT_LICENCE_CATEGORIES = {"technical", "customization", "other"}
# These go to Codexa staff rather than the author.
CODEXA_CATEGORIES = {"billing", "account", "licensing"}


def _ticket_role(user, ticket):
    if user.is_staff:
        return "staff"
    if ticket.customer_id == user.pk:
        return "customer"
    if ticket.vendor and ticket.vendor.user_id == user.pk:
        return "vendor"
    return None


@login_required
def ticket_list(request):
    qs = Ticket.objects.filter(Q(customer=request.user) | Q(vendor__user=request.user)).select_related("product", "vendor")
    return render(request, "support/ticket_list.html", {"tickets": qs})


@login_required
def ticket_create(request):
    licences = request.user.licences.select_related("product", "product__vendor")
    if request.method == "POST":
        lic = licences.filter(pk=request.POST.get("licence")).first()
        subject = (request.POST.get("subject") or "").strip()
        body = (request.POST.get("body") or "").strip()
        attachment, att_error = get_attachment(request)
        category = request.POST.get("category", "technical")
        if category not in Ticket.Category.values:
            category = Ticket.Category.OTHER
        to_author = bool(lic) and category not in CODEXA_CATEGORIES
        if not subject or not body:
            messages.error(request, "Subject and description are required.")
        elif att_error:
            messages.error(request, att_error)
        elif to_author and category in SUPPORT_LICENCE_CATEGORIES and not lic.support_active:
            if lic.can_renew_support:
                messages.error(request, f"Your support for “{lic.product.title}” has ended. Renew support to ask the author questions - bug reports are always accepted.")
            else:
                messages.error(request, f"“{lic.product.title}” has no active author support. You can still report a bug, or contact Codexa about licensing or billing.")
        else:
            t = Ticket.objects.create(
                customer=request.user, licence=lic, product=lic.product if lic else None, vendor=lic.product.vendor if to_author else None,
                subject=subject[:200], category=category, priority=request.POST.get("priority", "normal"),
                within_support_period=bool(lic and lic.support_active),
                status=Ticket.Status.AWAITING_VENDOR if to_author else Ticket.Status.ESCALATED,
            )
            TicketMessage.objects.create(ticket=t, author=request.user, body=body, attachment=attachment)
            if t.vendor:
                notify(t.vendor.user, "ticket_update", {"ticket": t}, url=f"/support/tickets/{t.number}/")
            messages.success(request, f"Ticket {t.number} created.")
            return redirect("support:ticket", number=t.number)
    return render(request, "support/ticket_create.html", {"licences": licences, "categories": Ticket.Category.choices, "priorities": Ticket.Priority.choices,
                                                          "preselect": request.POST.get("licence") or request.GET.get("licence"), "posted": request.POST})


@login_required
def ticket_detail(request, number):
    t = get_object_or_404(Ticket.objects.select_related("customer", "vendor__user", "product", "licence"), number=number)
    role = _ticket_role(request.user, t)
    if not role:
        raise Http404
    if request.method == "POST":
        action = request.POST.get("action", "reply")
        if action == "escalate" and role in ("customer", "vendor"):
            t.status = Ticket.Status.ESCALATED
        elif action == "resolve":
            t.status = Ticket.Status.RESOLVED
        elif action == "reopen" and role == "customer":
            t.status = Ticket.Status.AWAITING_VENDOR
        body = (request.POST.get("body") or "").strip()
        attachment, att_error = get_attachment(request)
        if att_error:
            messages.error(request, att_error)
            return redirect("support:ticket", number=number)
        if body:
            internal = bool(request.POST.get("internal")) and role in ("staff", "vendor")
            TicketMessage.objects.create(ticket=t, author=request.user, body=body, attachment=attachment, is_internal=internal)
            if action == "reply":
                t.status = Ticket.Status.AWAITING_CUSTOMER if role in ("vendor", "staff") else Ticket.Status.AWAITING_VENDOR
        t.save()
        other = t.customer if role != "customer" else (t.vendor.user if t.vendor else None)
        if other:
            notify(other, "ticket_update", {"ticket": t}, url=f"/support/tickets/{t.number}/")
        return redirect("support:ticket", number=number)
    msgs = t.messages.select_related("author")
    if role == "customer":
        msgs = msgs.filter(is_internal=False)
    return render(request, "support/ticket_detail.html", {"ticket": t, "messages_list": msgs, "role": role})


@login_required
def dispute_create(request, item_id):
    from apps.core.models import MarketplaceSettings

    item = get_object_or_404(OrderItem.objects.select_related("order", "product", "vendor"), pk=item_id, order__user=request.user)
    window = MarketplaceSettings.get().refund_window_days
    expired = item.order.paid_at and (timezone.now() - item.order.paid_at).days > window
    if request.method == "POST":
        reason = (request.POST.get("reason") or "").strip()
        evidence, att_error = get_attachment(request, "evidence")
        if not reason:
            messages.error(request, "Please explain the problem.")
        elif att_error:
            messages.error(request, att_error)
        elif Dispute.objects.filter(order_item=item, status__in=["open", "vendor_responded", "escalated"]).exists():
            messages.error(request, "There is already an open request for this item.")
        else:
            d = Dispute.objects.create(
                order_item=item, customer=request.user, kind=request.POST.get("kind", "refund"), reason_code=request.POST.get("reason_code", "other"),
                reason=reason, evidence=evidence, amount=item.net_amount + item.tax - item.refunded_amount,
                status=Dispute.Status.ESCALATED if expired else Dispute.Status.OPEN,
            )
            notify(item.vendor.user, "dispute_update", {"dispute": d}, url=f"/support/disputes/{d.number}/")
            messages.success(request, f"Request {d.number} submitted. The vendor has 3 days to respond before Codexa reviews it.")
            return redirect("support:dispute", number=d.number)
    return render(request, "support/dispute_create.html", {"item": item, "reasons": Dispute.Reason.choices, "expired": expired, "window": window})


@login_required
def dispute_detail(request, number):
    d = get_object_or_404(Dispute.objects.select_related("order_item__vendor__user", "order_item__order", "customer"), number=number)
    is_vendor = d.order_item.vendor.user_id == request.user.pk
    if not (d.customer_id == request.user.pk or is_vendor or request.user.is_staff):
        raise Http404
    if request.method == "POST":
        action = request.POST.get("action")
        if is_vendor and action == "respond":
            d.vendor_response = request.POST.get("body", "")[:5000]
            d.vendor_responded_at = timezone.now()
            d.status = Dispute.Status.VENDOR_RESPONDED
            if request.POST.get("accept_refund"):
                from apps.payments.services import refund_item

                refund_item(d.order_item, d.amount, f"Vendor approved refund ({d.number})", by=request.user, dispute=d)
                d.status = Dispute.Status.REFUNDED
                d.resolved_at = timezone.now()
            d.save()
            notify(d.customer, "dispute_update", {"dispute": d}, url=f"/support/disputes/{d.number}/")
        elif action == "escalate" and (d.customer_id == request.user.pk or is_vendor):
            d.status = Dispute.Status.ESCALATED
            d.save(update_fields=["status"])
        elif request.user.is_staff and action in ("approve", "reject"):
            d.resolution = request.POST.get("body", "")[:5000]
            d.resolved_by = request.user
            d.resolved_at = timezone.now()
            if action == "approve":
                from apps.payments.services import refund_item

                amount = request.POST.get("amount") or d.amount
                refund_item(d.order_item, amount, f"Dispute {d.number} approved", by=request.user, dispute=d)
                d.status = Dispute.Status.REFUNDED
            else:
                d.status = Dispute.Status.REJECTED
                earning = getattr(d.order_item, "earning", None)
                if earning and earning.status == "on_hold":
                    earning.status = "available"
                    earning.save(update_fields=["status"])
            d.save()
            for u in filter(None, [d.customer, d.order_item.vendor.user]):
                notify(u, "dispute_update", {"dispute": d}, url=f"/support/disputes/{d.number}/")
        return redirect("support:dispute", number=number)
    return render(request, "support/dispute_detail.html", {"dispute": d, "is_vendor": is_vendor})


def help_center(request):
    q = request.GET.get("q", "").strip()
    articles = KnowledgeBaseArticle.objects.filter(is_published=True)
    if q:
        articles = articles.filter(Q(title__icontains=q) | Q(body__icontains=q))
    sections = {}
    for a in articles:
        sections.setdefault(a.section, []).append(a)
    return render(request, "support/help_center.html", {"sections": sections, "faqs": FAQ.objects.filter(is_published=True), "q": q})


def article(request, slug):
    a = get_object_or_404(KnowledgeBaseArticle, slug=slug, is_published=True)
    KnowledgeBaseArticle.objects.filter(pk=a.pk).update(views=a.views + 1)
    return render(request, "support/article.html", {"article": a})
