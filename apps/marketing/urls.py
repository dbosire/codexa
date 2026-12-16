from django.urls import path

from . import views

app_name = "marketing"
urlpatterns = [
    path("membership/", views.plans, name="plans"),
    path("membership/<slug:slug>/subscribe/", views.subscribe, name="subscribe"),
    path("membership/cancel/<int:pk>/", views.cancel_subscription, name="cancel"),
    path("membership/resume/<int:pk>/", views.resume_subscription, name="resume"),
    path("membership/renew/<int:pk>/", views.renew_subscription, name="renew"),
    path("affiliates/", views.affiliate_dashboard, name="affiliate"),
    path("sale/<slug:slug>/", views.campaign, name="campaign"),
]
