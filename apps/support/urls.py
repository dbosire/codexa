from django.urls import path

from . import views

app_name = "support"
urlpatterns = [
    path("", views.help_center, name="help"),
    path("articles/<slug:slug>/", views.article, name="article"),
    path("tickets/", views.ticket_list, name="tickets"),
    path("tickets/new/", views.ticket_create, name="ticket_create"),
    path("tickets/<str:number>/", views.ticket_detail, name="ticket"),
    path("refund/<int:item_id>/", views.dispute_create, name="dispute_create"),
    path("disputes/<str:number>/", views.dispute_detail, name="dispute"),
]
