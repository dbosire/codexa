from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.utils.translation import get_language

from .models import BlogPost, Page


def page(request, slug):
    lang = (get_language() or "en")[:2]
    p = Page.objects.live().filter(slug=slug, language=lang).first() or get_object_or_404(Page.objects.live(), slug=slug, language="en")
    return render(request, "cms/page.html", {"page": p})


def blog_list(request):
    posts = Paginator(BlogPost.objects.live().select_related("author"), 12).get_page(request.GET.get("page"))
    return render(request, "cms/blog_list.html", {"page": posts})


def blog_detail(request, slug):
    post = get_object_or_404(BlogPost.objects.live(), slug=slug)
    return render(request, "cms/blog_detail.html", {"post": post, "recent": BlogPost.objects.live().exclude(pk=post.pk)[:3]})
