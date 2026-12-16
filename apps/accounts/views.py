from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from apps.core.utils import audit
from apps.messaging.services import send_sms

from .forms import DeactivateForm, NotificationPreferenceForm, PhoneCodeForm, PhoneForm, ProfileForm
from .models import NotificationPreference, PhoneVerification, User


@login_required
def profile_settings(request):
    form = ProfileForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        audit("account.profile_updated", request=request, target=request.user)
        messages.success(request, "Profile updated.")
        return redirect("accounts:settings")
    return render(request, "accounts/settings.html", {"form": form, "tab": "profile"})


@login_required
def notification_settings(request):
    prefs, _ = NotificationPreference.objects.get_or_create(user=request.user)
    form = NotificationPreferenceForm(request.POST or None, instance=prefs)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Notification preferences saved.")
        return redirect("accounts:notifications")
    return render(request, "accounts/settings.html", {"form": form, "tab": "notifications"})


@login_required
def security(request):
    from allauth.mfa.models import Authenticator

    has_totp = Authenticator.objects.filter(user=request.user, type=Authenticator.Type.TOTP).exists()
    if request.method == "POST" and request.POST.get("action") == "logout_all":
        request.user.force_logout()
        audit("account.logout_all", request=request, target=request.user)
        logout(request)
        messages.success(request, "Signed out of all devices.")
        return redirect("account_login")
    from apps.core.models import AuditLog

    recent = AuditLog.objects.filter(actor=request.user, action__startswith="account.")[:15]
    return render(request, "accounts/settings.html", {"tab": "security", "has_totp": has_totp, "recent": recent})


@login_required
def phone(request):
    step = "enter"
    form = PhoneForm(request.POST or None, initial={"phone": request.user.phone})
    code_form = PhoneCodeForm()
    if request.method == "POST" and "code" in request.POST:
        code_form = PhoneCodeForm(request.POST)
        pv = request.user.phone_verifications.filter(verified_at__isnull=True).order_by("-created_at").first()
        step = "verify"
        if code_form.is_valid() and pv and pv.verify_code(code_form.cleaned_data["code"]):
            if User.objects.filter(phone=pv.phone).exclude(pk=request.user.pk).exists():
                messages.error(request, "That number is linked to another account.")
            else:
                request.user.phone = pv.phone
                request.user.phone_verified = True
                request.user.save(update_fields=["phone", "phone_verified"])
                audit("account.phone_verified", request=request, target=request.user)
                messages.success(request, "Phone number verified.")
                return redirect("accounts:settings")
        else:
            messages.error(request, "Invalid or expired code.")
    elif request.method == "POST" and form.is_valid():
        pv, code = PhoneVerification.issue(request.user, form.cleaned_data["phone"])
        sent = send_sms(pv.phone, f"Your Codexa verification code is {code}. It expires in 10 minutes.")
        from django.conf import settings as dj_settings

        if not sent and dj_settings.DEBUG:
            # Development only: SMS provider not configured - print the code to the server console.
            import logging

            logging.getLogger(__name__).warning("DEV phone code for %s: %s", pv.phone, code)
        messages.info(request, "We sent a 6-digit code to your phone.")
        step = "verify"
    return render(request, "accounts/settings.html", {"tab": "phone", "form": form, "code_form": code_form, "step": step})


@login_required
def api_keys(request):
    from apps.api.models import SCOPES, APIKey, WebhookDelivery, WebhookEndpoint
    from apps.api.webhooks import UnsafeURL, check_url_safe, deliver, emit

    new_key = None
    if request.method == "POST":
        action = request.POST.get("action", "create_key")
        endpoint = WebhookEndpoint.objects.filter(pk=request.POST.get("endpoint"), user=request.user).first()
        if pk := request.POST.get("revoke"):
            APIKey.objects.filter(pk=pk, user=request.user).update(revoked=True)
            messages.success(request, "Key revoked.")
        elif action == "create_key":
            scopes = [s for s in request.POST.getlist("scopes") if s in dict(SCOPES)]
            _, new_key = APIKey.create_key(request.user, (request.POST.get("name") or "API key")[:80], scopes)
            audit("api_key.created", request=request, target=request.user)
        elif action == "create_endpoint":
            url = (request.POST.get("url") or "").strip()
            events = [e for e in request.POST.getlist("events") if e in dict(WebhookEndpoint.EVENTS)]
            try:
                check_url_safe(url)
                if not events:
                    raise UnsafeURL("Choose at least one event.")
                if request.user.webhook_endpoints.count() >= 10:
                    raise UnsafeURL("You can have at most 10 webhook endpoints.")
                ep = WebhookEndpoint.objects.create(user=request.user, url=url[:500], events=events, description=request.POST.get("description", "")[:120])
                audit("webhook.created", request=request, target=ep)
                messages.success(request, "Endpoint added. Use its signing secret to verify deliveries.")
            except UnsafeURL as e:
                messages.error(request, str(e))
        elif endpoint and action == "delete_endpoint":
            endpoint.delete()
            messages.success(request, "Endpoint deleted.")
        elif endpoint and action == "toggle_endpoint":
            endpoint.is_active = not endpoint.is_active
            endpoint.failures = 0
            endpoint.disabled_reason = ""
            endpoint.save()
        elif endpoint and action == "rotate_secret":
            from apps.api.models import _webhook_secret

            endpoint.secret = _webhook_secret()
            endpoint.save(update_fields=["secret"])
            messages.success(request, "Signing secret rotated - update your server.")
        elif endpoint and action == "test_endpoint":
            d = WebhookDelivery.objects.create(endpoint=endpoint, event="ping", payload={"event": "ping", "data": {"message": "Hello from Codexa"}})
            d.payload["id"] = str(d.uid)
            d.save(update_fields=["payload"])
            d = deliver(d)
            if d.delivered:
                messages.success(request, f"Test delivered ({d.status_code}).")
            else:
                messages.error(request, f"Test failed: {d.status_code or ''} {d.response[:160]}")
        return redirect("accounts:api_keys") if not new_key else render(request, "accounts/settings.html", _api_ctx(request, new_key))
    return render(request, "accounts/settings.html", _api_ctx(request, None))


def _api_ctx(request, new_key):
    from apps.api.models import SCOPES, WebhookDelivery, WebhookEndpoint

    return {
        "tab": "api", "keys": request.user.api_keys.filter(revoked=False), "scopes": SCOPES, "new_key": new_key,
        "endpoints": request.user.webhook_endpoints.all(), "webhook_events": WebhookEndpoint.EVENTS,
        "deliveries": WebhookDelivery.objects.filter(endpoint__user=request.user).select_related("endpoint")[:15],
    }


@login_required
def deactivate(request):
    form = DeactivateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = request.user
        if form.cleaned_data["action"] == "delete":
            audit("account.deleted", request=request, target=user)
            logout(request)
            user.anonymise()
            messages.success(request, "Your personal data has been deleted. Financial records are retained as required by law.")
        else:
            user.account_status = User.Status.DEACTIVATED
            from django.utils import timezone

            user.deactivated_at = timezone.now()
            user.save(update_fields=["account_status", "deactivated_at"])
            audit("account.deactivated", request=request, target=user)
            logout(request)
            messages.success(request, "Your account has been deactivated. Contact support to reactivate it.")
        return redirect("core:home")
    return render(request, "accounts/settings.html", {"tab": "deactivate", "form": form})
