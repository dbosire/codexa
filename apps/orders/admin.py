from django.contrib import admin

from .models import Cart, CartItem, Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("product", "vendor", "licence_type", "unit_price", "quantity", "discount", "tax", "net_amount", "commission_rate", "commission_amount", "vendor_earning", "refunded_amount", "status")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("number", "email", "status", "total", "currency", "total_charged", "fraud_score", "paid_at", "created_at")
    list_filter = ("status", "currency", "country")
    search_fields = ("number", "email", "invoice_number")
    readonly_fields = ("number", "subtotal", "discount_total", "tax_total", "total", "total_charged", "exchange_rate", "paid_at", "invoice_number", "ip_address", "user_agent", "terms_accepted_at", "terms_version")
    inlines = [OrderItemInline]


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ("pk", "user", "email", "is_active", "updated_at", "abandoned_notified_at")
    list_filter = ("is_active",)
    inlines = [CartItemInline]
