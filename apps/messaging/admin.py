from django.contrib import admin

from .models import Announcement, Conversation, Message, Notification, NotificationTemplate, Participant, SMSLog


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("sender", "body", "attachment", "created_at")


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("subject", "product", "is_reported", "last_message_at")
    list_filter = ("is_reported",)
    inlines = [MessageInline]

    def get_queryset(self, request):
        # Moderators only see reported conversations unless superuser (privacy).
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser else qs.filter(is_reported=True)


@admin.register(NotificationTemplate)
class NotificationTemplateAdmin(admin.ModelAdmin):
    list_display = ("key", "channel", "category", "is_active")
    list_filter = ("channel", "category")


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "audience", "is_published", "publish_at", "sent")
    actions = ["send_now"]

    @admin.action(description="Publish & notify audience")
    def send_now(self, request, qs):
        from .tasks import send_announcement

        for a in qs:
            a.is_published = True
            a.save(update_fields=["is_published"])
            send_announcement.delay(a.pk)


admin.site.register(Notification)
admin.site.register(Participant)
admin.site.register(SMSLog)
