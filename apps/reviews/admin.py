from django.contrib import admin

from .models import Comment, Review, ReviewReply, ReviewReport, ReviewVote


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("product", "user", "rating", "status", "suspicion_score", "helpful_count", "created_at")
    list_filter = ("status", "rating")
    search_fields = ("product__title", "user__email", "body")
    actions = ["publish", "hide", "remove_fraudulent"]

    def _set(self, qs, status):
        for r in qs:
            r.status = status
            r.save(update_fields=["status"])
            Review.refresh_product_rating(r.product)

    @admin.action(description="Publish")
    def publish(self, request, qs):
        self._set(qs, Review.Status.PUBLISHED)

    @admin.action(description="Hide")
    def hide(self, request, qs):
        self._set(qs, Review.Status.HIDDEN)

    @admin.action(description="Remove as fraudulent")
    def remove_fraudulent(self, request, qs):
        self._set(qs, Review.Status.REMOVED)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("product", "user", "is_author_reply", "status", "reported", "created_at")
    list_filter = ("status", "reported")


admin.site.register(ReviewReply)
admin.site.register(ReviewVote)
admin.site.register(ReviewReport)
