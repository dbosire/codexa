from django.urls import path

from . import views

app_name = "api"
urlpatterns = [
    path("docs/", views.docs, name="docs"),
    path("<str:version>/categories/", views.CategoryList.as_view(), name="categories"),
    path("<str:version>/products/", views.ProductList.as_view(), name="products"),
    path("<str:version>/products/autocomplete/", views.autocomplete, name="autocomplete"),
    path("<str:version>/products/<slug:slug>/", views.ProductDetail.as_view(), name="product"),
    path("<str:version>/licences/verify/", views.LicenceVerify.as_view(), name="licence_verify"),
    path("<str:version>/licences/activate/", views.LicenceActivate.as_view(), name="licence_activate"),
    path("<str:version>/licences/deactivate/", views.LicenceDeactivate.as_view(), name="licence_deactivate"),
    path("<str:version>/metering/authorize/", views.MeteringAuthorize.as_view(), name="metering_authorize"),
    path("<str:version>/metering/usage/", views.MeteringUsage.as_view(), name="metering_usage"),
    path("<str:version>/products/<slug:slug>/compatibility/", views.CompatibilityCheck.as_view(), name="compatibility"),
    path("<str:version>/orders/", views.MyOrders.as_view(), name="my_orders"),
    path("<str:version>/orders/<str:number>/", views.OrderVerify.as_view(), name="order_verify"),
    path("<str:version>/downloads/authorize/", views.DownloadAuthorize.as_view(), name="download_authorize"),
    path("<str:version>/vendor/products/", views.VendorProducts.as_view(), name="vendor_products"),
    path("<str:version>/vendor/products/<int:pk>/", views.VendorProductUpdate.as_view(), name="vendor_product"),
    path("<str:version>/vendor/sales/", views.VendorSales.as_view(), name="vendor_sales"),
]
