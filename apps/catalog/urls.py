from django.urls import path

from . import views

app_name = "catalog"
urlpatterns = [
    path("browse/", views.browse, name="browse"),
    path("search/autocomplete/", views.autocomplete, name="autocomplete"),
    path("category/<slug:slug>/", views.category, name="category"),
    path("tag/<slug:slug>/", views.tag, name="tag"),
    path("item/<slug:slug>/", views.product_detail, name="product"),
    path("item/<slug:slug>/preview/", views.preview, name="preview"),
    path("item/<slug:slug>/wishlist/", views.toggle_wishlist, name="wishlist_toggle"),
    path("item/<slug:slug>/comment/", views.post_comment, name="comment"),
    path("item/<slug:slug>/report/", views.report_copyright, name="report"),
    path("bundle/<slug:slug>/", views.bundle_detail, name="bundle"),
    path("industry/<slug:slug>/", views.industry, name="industry"),
] + [
    # /systems/ /apps/ /plugins/ … - explicit paths so they never shadow other top-level URLs
    path(f"{slug}/", views.type_landing, {"type_slug": slug}, name=f"type_{slug.replace('-', '_')}")
    for slug in views.TYPE_SLUGS
]
