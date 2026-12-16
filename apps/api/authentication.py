from django.utils import timezone
from rest_framework import authentication, exceptions, permissions

from apps.core.utils import hash_token

from .models import APIKey


class APIKeyAuthentication(authentication.BaseAuthentication):
    """`Authorization: Bearer cdx_xxxx.secret` or `X-Api-Key: cdx_xxxx.secret`."""

    keyword = "Bearer"

    def authenticate(self, request):
        raw = request.META.get("HTTP_X_API_KEY")
        if not raw:
            header = request.META.get("HTTP_AUTHORIZATION", "")
            if header.startswith(self.keyword + " ") and header[len(self.keyword) + 1:].startswith("cdx_"):
                raw = header[len(self.keyword) + 1:].strip()
        if not raw:
            return None
        key = APIKey.objects.select_related("user").filter(key_hash=hash_token(raw)).first()
        if not key or not key.is_valid:
            raise exceptions.AuthenticationFailed("Invalid or revoked API key.")
        if key.user.account_status != "active":
            raise exceptions.AuthenticationFailed("Account inactive.")
        APIKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return key.user, key

    def authenticate_header(self, request):
        return self.keyword


class HasScope(permissions.BasePermission):
    """Session users pass; API-key users need the view's `required_scope`."""

    def has_permission(self, request, view):
        scope = getattr(view, "required_scope", None)
        if not scope:
            return True
        if isinstance(request.auth, APIKey):
            return scope in request.auth.scopes
        return bool(request.user and request.user.is_authenticated)
