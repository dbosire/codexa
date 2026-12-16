from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect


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
