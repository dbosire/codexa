from django.urls import path

from . import views

app_name = "sandboxes"
urlpatterns = [
    path("item/<slug:slug>/sandbox/", views.launch_sandbox, name="launch"),
    path("sandbox/<uuid:uid>/", views.session, name="session"),
    path("vendor/products/<int:pk>/sandbox/", views.configure, name="configure"),
]
