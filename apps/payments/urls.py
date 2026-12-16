from django.urls import path

from . import views

app_name = "payments"
urlpatterns = [
    path("pay/<str:number>/<str:gateway>/", views.start, name="start"),
    path("status/<str:reference>/", views.status, name="status"),
    path("return/<str:reference>/", views.provider_return, name="return"),
    path("webhooks/mpesa-c2b-validation/", views.mpesa_c2b_validation, name="mpesa_validation"),
    path("webhooks/mpesa-b2c/", views.mpesa_b2c_result, name="mpesa_b2c"),
    path("webhooks/<str:gateway>/", views.webhook, name="webhook"),
]
