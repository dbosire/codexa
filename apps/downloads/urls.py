from django.urls import path

from . import views

app_name = "downloads"
urlpatterns = [
    path("request/<str:licence_key>/<int:file_id>/", views.request_download, name="request"),
    path("file/<str:token>/", views.serve, name="serve"),
    path("certificate/<str:licence_key>/", views.licence_certificate, name="certificate"),
]
