from django.urls import path

from . import customer, staff, vendor

app_name = "dashboard"
urlpatterns = [
    # Customer
    path("account/", customer.home, name="home"),
    path("account/downloads/", customer.downloads, name="downloads"),
    path("account/licences/<str:key>/", customer.licence_detail, name="licence"),
    path("account/orders/", customer.orders, name="orders"),
    path("account/wishlist/", customer.wishlist, name="wishlist"),
    path("account/subscriptions/", customer.subscriptions, name="subscriptions"),
    path("account/recent/clear/", customer.dismiss_recent, name="clear_recent"),
    # Vendor
    path("vendor/", vendor.vendor_home, name="vendor_home"),
    path("vendor/products/", vendor.products, name="vendor_products"),
    path("vendor/products/new/", vendor.product_edit, name="vendor_product_new"),
    path("vendor/products/<int:pk>/", vendor.product_edit, name="vendor_product_edit"),
    path("vendor/products/<int:pk>/submit/", vendor.product_submit, name="vendor_product_submit"),
    path("vendor/products/<int:pk>/toggle-sales/", vendor.product_toggle_sales, name="vendor_product_toggle"),
    path("vendor/products/<int:pk>/archive/", vendor.product_archive, name="vendor_product_archive"),
    path("vendor/products/<int:pk>/licences/", vendor.licence_options, name="vendor_licences"),
    path("vendor/products/<int:pk>/compatibility/", vendor.compatibility, name="vendor_compatibility"),
    path("vendor/bundles/", vendor.bundles, name="vendor_bundles"),
    path("vendor/bundles/new/", vendor.bundle_edit, name="vendor_bundle_new"),
    path("vendor/bundles/<int:pk>/", vendor.bundle_edit, name="vendor_bundle_edit"),
    path("account/updates/", customer.update_centre, name="updates"),
    path("vendor/products/<int:pk>/media/<int:media_id>/delete/", vendor.media_delete, name="vendor_media_delete"),
    path("vendor/products/<int:pk>/versions/new/", vendor.version_new, name="vendor_version_new"),
    path("vendor/upload/chunk/", vendor.chunk_upload, name="vendor_chunk_upload"),
    path("vendor/sales/", vendor.sales, name="vendor_sales"),
    path("vendor/earnings/", vendor.earnings, name="vendor_earnings"),
    path("vendor/earnings/payout-settings/", vendor.payout_settings, name="vendor_payout_settings"),
    path("vendor/statement/", vendor.statement, name="vendor_statement"),
    path("vendor/storefront/", vendor.storefront_settings, name="vendor_storefront"),
    path("vendor/documents/", vendor.documents, name="vendor_documents"),
    path("vendor/reviews/", vendor.reviews, name="vendor_reviews"),
    path("vendor/coupons/", vendor.coupons, name="vendor_coupons"),
    path("vendor/analytics/", vendor.analytics, name="vendor_analytics"),
    # Staff
    path("staff/", staff.staff_home, name="staff_home"),
    path("staff/review/", staff.review_queue, name="staff_review_queue"),
    path("staff/review/<int:pk>/", staff.review_product, name="staff_review_product"),
    path("staff/inspect/<int:file_id>/", staff.inspect_file, name="staff_inspect_file"),
    path("staff/vendors/", staff.vendor_applications, name="staff_vendors"),
    path("staff/vendors/<int:pk>/decide/", staff.vendor_decide, name="staff_vendor_decide"),
    path("staff/withdrawals/", staff.withdrawals, name="staff_withdrawals"),
    path("staff/reports/", staff.reports, name="staff_reports"),
    path("staff/audit/", staff.audit_log, name="staff_audit"),
]
