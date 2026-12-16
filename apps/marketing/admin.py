from django.contrib import admin

from apps.finance.services import post_affiliate_commission

from .models import Affiliate, AffiliateClick, AffiliateCommission, Campaign, Coupon, CouponRedemption, Subscription, SubscriptionPlan


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ("code", "scope", "vendor", "discount_type", "value", "used_count", "usage_limit", "expires_at", "is_active", "channel")
    list_filter = ("scope", "discount_type", "is_active", "channel")
    search_fields = ("code",)
    filter_horizontal = ("products", "categories")


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "vendor", "discount_percent", "starts_at", "ends_at", "is_active", "impressions", "clicks")
    prepopulated_fields = {"slug": ("name",)}
    filter_horizontal = ("products", "categories")


@admin.register(Affiliate)
class AffiliateAdmin(admin.ModelAdmin):
    list_display = ("user", "code", "status", "commission_rate", "created_at")
    list_filter = ("status",)


@admin.register(AffiliateCommission)
class AffiliateCommissionAdmin(admin.ModelAdmin):
    list_display = ("affiliate", "order", "amount", "rate", "status", "fraud_flags")
    list_filter = ("status",)
    actions = ["approve", "reject"]

    @admin.action(description="Approve commissions")
    def approve(self, request, qs):
        for c in qs.filter(status="pending"):
            if c.fraud_flags:  # flagged ones were not posted at sale time
                post_affiliate_commission(c.affiliate, c.order, c.amount)
            c.status = "approved"
            c.save(update_fields=["status"])

    @admin.action(description="Reject commissions")
    def reject(self, request, qs):
        from apps.finance.services import account, affiliate_account, post

        for c in qs.filter(status="pending"):
            if not c.fraud_flags and c.amount:  # already posted at sale time → reverse it
                post("affiliate_reversal", f"Affiliate commission rejected {c.order.number}",
                     [(affiliate_account(c.affiliate), c.amount, 0, ""), (account("5100"), 0, c.amount, "")], order=c.order)
            c.status = "rejected"
            c.save(update_fields=["status"])


admin.site.register(CouponRedemption)
admin.site.register(AffiliateClick)
admin.site.register(SubscriptionPlan)
admin.site.register(Subscription)
