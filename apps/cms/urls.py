from django.urls import path

from . import views

app_name = "cms"
urlpatterns = [
    path("blog/", views.blog_list, name="blog"),
    path("blog/<slug:slug>/", views.blog_detail, name="blog_detail"),
    path("p/<slug:slug>/", views.page, name="page"),
]
