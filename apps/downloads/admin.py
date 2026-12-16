from django.contrib import admin

from .models import DownloadLog, DownloadToken


@admin.register(DownloadLog)
class DownloadLogAdmin(admin.ModelAdmin):
    list_display = ("licence", "product_file", "version", "user", "ip_address", "created_at")
    search_fields = ("licence__key", "user__email", "ip_address")
    readonly_fields = [f.name for f in DownloadLog._meta.fields]


@admin.register(DownloadToken)
class DownloadTokenAdmin(admin.ModelAdmin):
    list_display = ("licence", "product_file", "user", "expires_at", "uses", "max_uses")
    readonly_fields = ("token_hash",)
