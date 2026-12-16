"""Unified notifications: in-app + email + SMS, honouring user preferences and admin templates."""
import logging

import requests
from django.conf import settings
from django.core.mail import send_mail
from django.template import Context, Template

log = logging.getLogger(__name__)

# Fallback copy used when no admin template exists. (title, body, preference-category)
DEFAULTS = {
    "order_paid": ("Payment received - order {{ order.number }}", "Thanks! Your purchase is ready. Download your files and licence certificate from your Codexa dashboard.", "orders"),
    "vendor_new_sale": ("New sale: {{ item.product_title }}", "You sold {{ item.product_title }} ({{ item.licence_type }}). Earnings: ${{ item.vendor_earning }}.", "orders"),
    "vendor_approved": ("Your Codexa store is approved 🎉", "{{ vendor.store_name }} can now publish products.", "orders"),
    "vendor_rejected": ("Vendor application update", "Unfortunately your application for {{ vendor.store_name }} was not approved. {{ vendor.rejection_reason }}", "orders"),
    "product_review_decision": ("Review decision: {{ product.title }}", "Your submission was {{ decision }}. {{ notes }}", "reviews"),
    "product_updated": ("Update available: {{ product.title }} v{{ version.version }}", "{{ version.release_notes|truncatechars:240 }}", "product_updates"),
    "product_security_update": ("Security update: {{ product.title }} v{{ version.version }}", "An urgent security update is available. Please update as soon as possible.", "product_updates"),
    "new_review": ("New {{ review.rating }}★ review on {{ review.product.title }}", "{{ review.body|truncatechars:200 }}", "reviews"),
    "new_comment": ("New comment on {{ product.title }}", "{{ comment.body|truncatechars:200 }}", "messages"),
    "new_message": ("New message: {{ conversation.subject }}", "{{ message.body|truncatechars:200 }}", "messages"),
    "ticket_update": ("Ticket {{ ticket.number }} updated", "{{ ticket.subject }} - status: {{ ticket.get_status_display }}", "support"),
    "dispute_update": ("Dispute {{ dispute.number }} updated", "Status: {{ dispute.get_status_display }}. {{ dispute.resolution }}", "support"),
    "refund_processed": ("Refund processed", "A refund of ${{ refund.amount_base }} was processed for {{ item.product_title }}.", "orders"),
    "withdrawal_update": ("Withdrawal {{ withdrawal.reference }}: {{ withdrawal.get_status_display }}", "Amount: {{ withdrawal.amount }}", "orders"),
    "abandoned_cart": ("You left something in your cart", "Your items are still waiting. Complete your purchase at {{ site_url }}/cart/", "marketing"),
    "webhook_disabled": ("Webhook endpoint disabled", "We stopped sending events to {{ endpoint.url }}: {{ endpoint.disabled_reason }}. Fix it and re-enable it in Settings → API.", "support"),
    "subscription_renewed": ("Membership renewed: {{ subscription.plan.name }}", "Thanks! Your membership now runs until {{ subscription.current_period_end|date }}.", "orders"),
    "subscription_renewal_due": ("Renew your {{ subscription.plan.name }} membership", "Your membership ends {{ subscription.current_period_end|date }}. Renew in one click: {{ site_url }}/membership/renew/{{ subscription.pk }}/", "orders"),
    "subscription_renewal_prompt": ("Approve your membership renewal", "Check your phone and enter your M-Pesa PIN to renew {{ subscription.plan.name }} (KES {{ payment.amount|floatformat:0 }}).", "transactions"),
    "subscription_payment_failed": ("Membership payment failed", "We couldn't renew {{ subscription.plan.name }}{% if reason %} ({{ reason }}){% endif %}. You keep access until {{ subscription.grace_until|default:subscription.current_period_end|date }} - renew at {{ site_url }}/membership/renew/{{ subscription.pk }}/", "transactions"),
    "subscription_expiring": ("Your membership expires soon", "Your {{ subscription.plan.name }} plan ends on {{ subscription.current_period_end|date }}.", "orders"),
    "support_expiring": ("Support for {{ licence.product.title }} ends {{ licence.supported_until|date }}", "Renew {{ licence.product.support_extension_months }} more months of author support for ${{ licence.support_renewal_price }}. Renew from {{ site_url }}/account/downloads/ - new months are added to the end of your current period.", "orders"),
    "support_expired": ("Support for {{ licence.product.title }} has ended", "You can still download updates and report bugs. To ask the author questions again, renew support for ${{ licence.support_renewal_price }} at {{ site_url }}/account/downloads/", "orders"),
    "announcement": ("{{ announcement.title }}", "{{ announcement.body|truncatechars:300 }}", "marketing"),
    "phone_code": ("Codexa verification code", "Your Codexa code is {{ code }}. It expires in 10 minutes.", "transactions"),
}


def _render(text, ctx):
    # Plain-text channels (email/SMS/in-app): no HTML escaping.
    return Template(text).render(Context({**ctx, "site_url": settings.SITE_URL}, autoescape=False))


def _resolve(key, channel, ctx):
    from .models import NotificationTemplate

    tpl = NotificationTemplate.objects.filter(key=key, channel=channel, is_active=True).first()
    d = DEFAULTS.get(key, (key.replace("_", " ").title(), "", "orders"))
    if tpl:
        return _render(tpl.subject or d[0], ctx), _render(tpl.body, ctx), tpl.category
    return _render(d[0], ctx), _render(d[1], ctx), d[2]


def notify(user, key, ctx, url="", sms=False):
    from .models import Notification

    if user is None:
        return
    title, body, category = _resolve(key, "in_app", ctx)
    Notification.objects.create(user=user, key=key, title=title[:200], body=body, url=url)
    prefs = getattr(user, "notification_prefs", None)
    if user.account_status == "active" and (prefs is None or prefs.allows("email", category)):
        etitle, ebody, _ = _resolve(key, "email", ctx)
        if url:
            ebody += f"\n\n{settings.SITE_URL}{url}"
        send_safely(user.email, etitle, ebody)
    if sms and user.phone and user.phone_verified and (prefs is None or prefs.sms_transactions):
        _, sbody, _ = _resolve(key, "sms", ctx)
        send_sms(user.phone, f"Codexa: {sbody}"[:160])


def notify_email(email, key, ctx):
    title, body, _ = _resolve(key, "email", ctx)
    send_safely(email, title, body)


def notify_order_parties(order_item, key, ctx):
    order = order_item.order
    if order.user:
        notify(order.user, key, ctx, url=order.get_absolute_url())
    else:
        notify_email(order.email, key, ctx)
    notify(order_item.vendor.user, key, ctx, url="/vendor/sales/")


def send_safely(to, subject, body):
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
    except Exception:  # noqa: BLE001 - never break business flows on email errors
        log.exception("Email to %s failed", to)


def send_sms(phone, message):
    """Africa's Talking SMS (works across Kenya/Africa). Logged; no-op when not configured."""
    from .models import SMSLog

    entry = SMSLog.objects.create(phone=phone, message=message[:480])
    cfg = settings.SMS
    if not cfg["API_KEY"]:
        entry.status = "skipped_not_configured"
        entry.save(update_fields=["status"])
        log.info("SMS (not sent, provider not configured) to %s: %s", phone, message)
        return False
    host = "api.sandbox.africastalking.com" if cfg["USERNAME"] == "sandbox" else "api.africastalking.com"
    try:
        r = requests.post(
            f"https://{host}/version1/messaging",
            data={"username": cfg["USERNAME"], "to": phone, "message": message, **({"from": cfg["SENDER_ID"]} if cfg["SENDER_ID"] else {})},
            headers={"apiKey": cfg["API_KEY"], "Accept": "application/json"},
            timeout=15,
        )
        entry.provider_response = r.json()
        entry.status = "sent" if r.ok else "failed"
    except Exception as e:  # noqa: BLE001
        entry.status = "failed"
        entry.provider_response = {"error": str(e)}
    entry.save(update_fields=["status", "provider_response"])
    return entry.status == "sent"


def start_conversation(sender, recipient, subject, body, product=None, attachment=None):
    from django.utils import timezone

    from .models import Conversation, Message, Participant

    conv = Conversation.objects.create(subject=subject[:200], product=product)
    Participant.objects.create(conversation=conv, user=sender, last_read_at=timezone.now())
    Participant.objects.create(conversation=conv, user=recipient)
    msg = Message.objects.create(conversation=conv, sender=sender, body=body, attachment=attachment)
    notify(recipient, "new_message", {"conversation": conv, "message": msg}, url=f"/account/messages/{conv.pk}/")
    return conv
