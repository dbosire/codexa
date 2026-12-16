from django.contrib import admin
from django.db.models import Sum

from .models import AIUsageLog, CodeReport


@admin.register(AIUsageLog)
class AIUsageLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "feature", "user", "served_by", "input_tokens", "output_tokens", "cost_usd", "ok", "error")
    list_filter = ("feature", "ok")
    readonly_fields = [f.name for f in AIUsageLog._meta.fields]

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "title": f"AI usage - total ${AIUsageLog.objects.aggregate(t=Sum('cost_usd'))['t'] or 0:.2f}"}
        return super().changelist_view(request, extra_context)


@admin.register(CodeReport)
class CodeReportAdmin(admin.ModelAdmin):
    list_display = ("product_file", "status", "score", "grade", "ai_used", "updated_at")
    list_filter = ("status", "grade", "ai_used")
