from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from apps.catalog.models import Category, Product
from apps.cms.models import BlogPost, Page
from apps.vendors.models import VendorProfile


class ProductSitemap(Sitemap):
    changefreq = "weekly"
    priority = 0.9
    limit = 5000

    def items(self):
        return Product.objects.published().order_by("pk")

    def lastmod(self, obj):
        return obj.last_updated_at or obj.updated_at


class CategorySitemap(Sitemap):
    changefreq = "daily"
    priority = 0.8

    def items(self):
        return Category.objects.filter(is_active=True)


class VendorSitemap(Sitemap):
    changefreq = "weekly"
    priority = 0.6

    def items(self):
        return VendorProfile.objects.filter(status="approved")


class PageSitemap(Sitemap):
    priority = 0.4

    def items(self):
        return Page.objects.live()


class BlogSitemap(Sitemap):
    priority = 0.5

    def items(self):
        return BlogPost.objects.live()

    def lastmod(self, obj):
        return obj.updated_at


class StaticSitemap(Sitemap):
    priority = 1.0

    def items(self):
        return ["core:home", "catalog:browse", "marketing:plans", "support:help", "cms:blog"]

    def location(self, item):
        return reverse(item)


SITEMAPS = {"static": StaticSitemap, "products": ProductSitemap, "categories": CategorySitemap, "vendors": VendorSitemap, "pages": PageSitemap, "blog": BlogSitemap}
