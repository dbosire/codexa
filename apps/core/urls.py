from django.urls import path

from . import attachments, views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("currency/", views.set_currency, name="set_currency"),
    path("consent/", views.cookie_consent, name="consent"),
    path("account/privacy/", views.privacy_center, name="privacy_center"),
    path("account/privacy/export/", views.export_my_data, name="export_data"),
    path("attachments/<str:kind>/<int:pk>/", attachments.attachment, name="attachment"),
    path("robots.txt", views.robots_txt, name="robots"),
    path("health/", views.health, name="health"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="sw"),
]
