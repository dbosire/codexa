from django.urls import path

from . import views

app_name = "orders"
urlpatterns = [
    path("cart/", views.cart_view, name="cart"),
    path("cart/add/<slug:slug>/", views.cart_add, name="add"),
    path("cart/item/<int:item_id>/", views.cart_update, name="update"),
    path("cart/bundle/<slug:slug>/", views.cart_add_bundle, name="add_bundle"),
    path("cart/renew-support/<str:key>/", views.renew_support, name="renew_support"),
    path("cart/coupon/", views.apply_coupon, name="coupon"),
    path("checkout/", views.checkout, name="checkout"),
    path("orders/<str:number>/", views.order_detail, name="detail"),
    path("orders/<str:number>/invoice/", views.invoice, name="invoice"),
]
