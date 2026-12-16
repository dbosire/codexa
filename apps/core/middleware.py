import ipaddress

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect


class ClientIPMiddleware:
    """Restore the visitor's IP when Codexa sits behind Apache on a unix socket.

    Over a socket REMOTE_ADDR is empty, and allauth refuses logins without a client IP.
    Apache sets X-Real-IP from its own REMOTE_ADDR (overwriting anything the client sent),
    so the header is trusted only when REMOTE_ADDR is empty (only Apache can reach the
    socket) or when TRUSTED_CLIENT_IP_HEADER is set explicitly. X-Forwarded-For is then
    replaced with the real IP so code reading it cannot be spoofed.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.header = "HTTP_" + settings.TRUSTED_CLIENT_IP_HEADER.upper().replace("-", "_")
        self.always = settings.TRUSTED_CLIENT_IP_HEADER_ALWAYS

    def __call__(self, request):
        meta = request.META
        if self.always or not meta.get("REMOTE_ADDR"):
            raw = meta.get(self.header, "").strip()
            try:
                ip = str(ipaddress.ip_address(raw))
            except ValueError:
                ip = None
            if ip:
                meta["REMOTE_ADDR"] = ip
                meta["HTTP_X_FORWARDED_FOR"] = ip
        return self.get_response(request)


class AccountStatusMiddleware:
    """Force-logout suspended/deactivated accounts and sessions revoked by an administrator."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            if user.account_status != "active":
                logout(request)
                messages.error(request, "Your account is not active. Please contact support.")
                return redirect("account_login")
            stamp = request.session.get("session_epoch")
            if stamp is None:
                request.session["session_epoch"] = user.session_epoch
            elif stamp != user.session_epoch:
                logout(request)
                messages.info(request, "You have been signed out. Please sign in again.")
                return redirect("account_login")
        return self.get_response(request)
