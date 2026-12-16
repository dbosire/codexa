from django.contrib import admin

from .models import FAQ, Banner, BlogPost, HomeSection, MenuItem, Page, SEOOverride


@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "language", "kind", "status", "publish_at", "version")
    list_filter = ("kind", "status", "language")
    prepopulated_fields = {"slug": ("title",)}


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "status", "publish_at")
    list_filter = ("status", "language")
    prepopulated_fields = {"slug": ("title",)}


@admin.register(Banner)
class BannerAdmin(admin.ModelAdmin):
    list_display = ("title", "placement", "order", "is_active", "starts_at", "ends_at")
    list_editable = ("order", "is_active")


@admin.register(HomeSection)
class HomeSectionAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "category", "limit", "order", "is_active")
    list_editable = ("order", "is_active", "limit")


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ("label", "menu", "url", "order", "is_active")
    list_editable = ("order", "is_active")


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ("question", "section", "order", "is_published")
    list_editable = ("order", "is_published")


admin.site.register(SEOOverride)
