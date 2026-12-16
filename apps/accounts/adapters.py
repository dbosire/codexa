from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from apps.core.models import MarketplaceSettings
from apps.core.utils import audit


class AccountAdapter(DefaultAccountAdapter):
    def save_user(self, request, user, form, commit=True):
        user = super().save_user(request, user, form, commit=False)
        if not user.username:
            base = (user.email or "user").split("@")[0][:20]
            user.username = self.generate_unique_username([base, "user"])
        user.terms_accepted_version = MarketplaceSettings.get().terms_version
        if commit:
            user.save()
            audit("account.registered", request=request, actor=user, target=user)
        return user

    def is_open_for_signup(self, request):
        return not MarketplaceSettings.get().maintenance_mode

    def login(self, request, user):
        super().login(request, user)
        request.session["session_epoch"] = user.session_epoch
        audit("account.login", request=request, actor=user, target=user)


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        if not user.display_name:
            user.display_name = (data.get("name") or f"{data.get('first_name', '')} {data.get('last_name', '')}").strip()
        return user
