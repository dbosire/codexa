from django.contrib.auth.signals import user_logged_out, user_login_failed
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.core.utils import audit

from .models import NotificationPreference, User


@receiver(post_save, sender=User)
def create_preferences(sender, instance, created, **kwargs):
    if created:
        NotificationPreference.objects.get_or_create(user=instance)


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user:
        audit("account.logout", request=request, actor=user, target=user)


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    audit("account.login_failed", request=request, email=str(credentials.get("email") or credentials.get("username") or ""))
