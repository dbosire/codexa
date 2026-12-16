from django.urls import path

from . import views

app_name = "vendors"
urlpatterns = [
    path("sell/apply/", views.apply, name="apply"),
    path("store/<slug:slug>/", views.storefront, name="storefront"),
    path("store/<slug:slug>/follow/", views.follow, name="follow"),
]
