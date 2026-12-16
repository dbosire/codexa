from django.contrib import admin

from apps.core.utils import audit

from .models import (
    Industry,
    Category, CategoryAttribute, CopyrightReport, Product, ProductFile, ProductMedia, ProductStat,
    ProductVersion, RecentlyViewed, SearchQuery, SubmissionReview, Tag, Wishlist,
)


class AttributeInline(admin.TabularInline):
    model = CategoryAttribute
    extra = 0
    prepopulated_fields = {"key": ("name",)}


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("__str__", "slug", "is_active", "is_featured", "order", "review_team", "commission_rate")
    list_filter = ("is_active", "is_featured", "parent")
    list_editable = ("is_active", "is_featured", "order")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [AttributeInline]


@admin.register(Industry)
class IndustryAdmin(admin.ModelAdmin):
    list_display = ("name", "icon", "is_featured", "order")
    list_editable = ("is_featured", "order")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


class MediaInline(admin.TabularInline):
    model = ProductMedia
    extra = 0


class VersionInline(admin.TabularInline):
    model = ProductVersion
    extra = 0
    fields = ("version", "release_type", "status", "is_current", "is_urgent", "created_at")
    readonly_fields = ("created_at",)
    show_change_link = True


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("title", "vendor", "primary_category", "price", "status", "sales_enabled", "is_featured", "is_editors_pick", "sales_count", "rating_avg", "published_at")
    list_filter = ("status", "item_type", "industries", "is_featured", "is_editors_pick", "is_free", "primary_category")
    list_editable = ("is_featured", "is_editors_pick")
    search_fields = ("title", "vendor__store_name", "keywords")
    raw_id_fields = ("vendor",)
    filter_horizontal = ("categories", "tags", "industries")
    inlines = [MediaInline, VersionInline]
    actions = ["suspend", "unsuspend", "remove_for_policy"]

    @admin.action(description="Suspend selected products")
    def suspend(self, request, qs):
        for p in qs:
            p.status = Product.Status.SUSPENDED
            p.save(update_fields=["status"])
            audit("product.suspended", request=request, target=p)

    @admin.action(description="Re-publish suspended products")
    def unsuspend(self, request, qs):
        for p in qs.filter(status=Product.Status.SUSPENDED):
            p.publish()
            audit("product.unsuspended", request=request, target=p)

    @admin.action(description="Remove (policy violation) - archives & disables sales")
    def remove_for_policy(self, request, qs):
        for p in qs:
            p.status = Product.Status.ARCHIVED
            p.sales_enabled = False
            p.moderation_note = "Removed for marketplace policy violation"
            p.save()
            audit("product.removed_policy", request=request, target=p)


class FileInline(admin.TabularInline):
    model = ProductFile
    extra = 0
    fields = ("kind", "original_name", "size", "sha256", "scan_status")
    readonly_fields = ("original_name", "size", "sha256", "scan_status")


@admin.register(ProductVersion)
class ProductVersionAdmin(admin.ModelAdmin):
    list_display = ("product", "version", "release_type", "status", "is_current", "is_urgent", "created_at")
    list_filter = ("status", "release_type")
    inlines = [FileInline]
    actions = ["withdraw"]

    @admin.action(description="Withdraw problematic version")
    def withdraw(self, request, qs):
        for v in qs:
            v.status = ProductVersion.Status.WITHDRAWN
            v.is_current = False
            v.withdrawn_reason = "Withdrawn by administrator"
            v.save()
            nxt = v.product.versions.filter(status="approved").order_by("-created_at").first()
            if nxt:
                nxt.make_current()
            audit("version.withdrawn", request=request, target=v)


@admin.register(ProductFile)
class ProductFileAdmin(admin.ModelAdmin):
    list_display = ("original_name", "version", "kind", "size", "scan_status", "created_at")
    list_filter = ("scan_status", "kind")
    readonly_fields = ("sha256", "scan_report")


@admin.register(SubmissionReview)
class SubmissionReviewAdmin(admin.ModelAdmin):
    list_display = ("product", "version", "reviewer", "decision", "created_at")
    list_filter = ("decision",)


@admin.register(CopyrightReport)
class CopyrightReportAdmin(admin.ModelAdmin):
    list_display = ("product", "reporter_email", "status", "created_at")
    list_filter = ("status",)


@admin.register(SearchQuery)
class SearchQueryAdmin(admin.ModelAdmin):
    list_display = ("term", "results", "user", "created_at")
    search_fields = ("term",)


admin.site.register(ProductStat)
admin.site.register(Wishlist)
admin.site.register(RecentlyViewed)
