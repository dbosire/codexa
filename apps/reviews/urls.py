from django.urls import path

from . import views

app_name = "reviews"
urlpatterns = [
    path("item/<int:item_id>/", views.submit, name="submit"),
    path("<int:review_id>/reply/", views.reply, name="reply"),
    path("<int:review_id>/vote/", views.vote, name="vote"),
    path("<int:review_id>/report/", views.report, name="report"),
]
