from django.urls import path

from . import views

app_name = "ai"
urlpatterns = [
    path("search/ai/", views.smart_search, name="smart_search"),
    path("vendor/ai/listing/", views.listing_assistant, name="listing_assistant"),
    path("vendor/ai/docs/<int:version_id>/", views.regenerate_docs, name="regenerate_docs"),
    path("vendor/ai/translate/<int:pk>/", views.translate, name="translate"),
    path("vendor/ai/translation/<int:pk>/", views.save_translation, name="save_translation"),
    path("vendor/ai/review/<int:file_id>/rerun/", views.rerun_review, name="rerun_review"),
    path("code-review/<int:file_id>/", views.code_report, name="code_report"),
]
