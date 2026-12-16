from django.contrib import admin

from .models import Dispute, KnowledgeBaseArticle, Ticket, TicketMessage


class TicketMessageInline(admin.StackedInline):
    model = TicketMessage
    extra = 1
    fields = ("author", "body", "attachment", "is_internal")


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("number", "subject", "customer", "vendor", "category", "priority", "status", "assigned_to", "last_activity_at")
    list_filter = ("status", "priority", "category")
    search_fields = ("number", "subject", "customer__email")
    inlines = [TicketMessageInline]


@admin.register(Dispute)
class DisputeAdmin(admin.ModelAdmin):
    list_display = ("number", "kind", "order_item", "customer", "amount", "status", "created_at")
    list_filter = ("kind", "status", "reason_code")
    search_fields = ("number", "order_item__order__number", "customer__email")


@admin.register(KnowledgeBaseArticle)
class KnowledgeBaseArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "section", "audience", "is_published", "views")
    prepopulated_fields = {"slug": ("title",)}
