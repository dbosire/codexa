from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("settings/", views.profile_settings, name="settings"),
    path("settings/notifications/", views.notification_settings, name="notifications"),
    path("settings/security/", views.security, name="security"),
    path("settings/phone/", views.phone, name="phone"),
    path("settings/api/", views.api_keys, name="api_keys"),
    path("settings/deactivate/", views.deactivate, name="deactivate"),
]
