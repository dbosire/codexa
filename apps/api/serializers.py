from rest_framework import serializers

from apps.catalog.models import Category, Product
from apps.orders.models import Order, OrderItem


class CategorySerializer(serializers.ModelSerializer):
    parent = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "parent", "description", "icon", "is_featured"]


class ProductListSerializer(serializers.ModelSerializer):
    vendor = serializers.CharField(source="vendor.store_name")
    vendor_slug = serializers.CharField(source="vendor.slug")
    category = serializers.CharField(source="primary_category.slug")
    price = serializers.DecimalField(source="current_price", max_digits=10, decimal_places=2)
    url = serializers.SerializerMethodField()
    thumbnail = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ["id", "title", "slug", "short_description", "item_type", "vendor", "vendor_slug", "category", "price", "is_free", "on_sale",
                  "rating_avg", "rating_count", "sales_count", "published_at", "last_updated_at", "url", "thumbnail"]

    def get_url(self, obj):
        req = self.context.get("request")
        return req.build_absolute_uri(obj.get_absolute_url()) if req else obj.get_absolute_url()

    def get_thumbnail(self, obj):
        req = self.context.get("request")
        if not obj.thumbnail:
            return None
        return req.build_absolute_uri(obj.thumbnail.url) if req else obj.thumbnail.url


class ProductDetailSerializer(ProductListSerializer):
    tags = serializers.SlugRelatedField(many=True, read_only=True, slug_field="name")
    version = serializers.SerializerMethodField()
    licences = serializers.SerializerMethodField()

    class Meta(ProductListSerializer.Meta):
        fields = ProductListSerializer.Meta.fields + ["description", "features", "requirements", "compatible_with", "languages", "frameworks",
                                                      "platforms", "demo_url", "documentation_url", "support_months", "tags", "version", "licences", "attributes",
                                                      "industries", "deployment", "modules", "user_roles", "includes_admin_panel", "includes_mobile_app",
                                                      "includes_source_code", "white_label", "multi_tenant", "installation_price", "host_platform"]

    industries = serializers.SlugRelatedField(many=True, read_only=True, slug_field="slug")
    modules = serializers.SerializerMethodField()
    user_roles = serializers.SerializerMethodField()

    def get_modules(self, obj):
        return [{"name": n, "detail": d} for n, d in obj.module_list()]

    def get_user_roles(self, obj):
        return obj.role_list()

    def get_version(self, obj):
        v = obj.current_version
        return {"version": v.version, "released_at": v.released_at, "release_notes": v.release_notes} if v else None

    def get_licences(self, obj):
        return [{"type": o.licence_type.name, "slug": o.licence_type.slug, "price": str(o.effective_price())} for o in obj.licence_options()]


class VendorProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["id", "title", "slug", "status", "price", "sale_price", "sales_enabled", "sales_count", "view_count", "download_count", "rating_avg", "rating_count", "last_updated_at"]
        read_only_fields = ["id", "slug", "status", "sales_count", "view_count", "download_count", "rating_avg", "rating_count", "last_updated_at"]


class SaleSerializer(serializers.ModelSerializer):
    order = serializers.CharField(source="order.number")
    paid_at = serializers.DateTimeField(source="order.paid_at")
    licence = serializers.CharField(source="licence_type.name")
    purchase_code = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = ["id", "order", "paid_at", "product_id", "product_title", "licence", "quantity", "net_amount", "commission_amount", "vendor_earning", "refunded_amount", "status", "purchase_code"]

    def get_purchase_code(self, obj):
        lic = getattr(obj, "licence", None)
        return str(lic.purchase_code) if lic else None


class OrderSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["number", "status", "currency", "subtotal", "discount_total", "tax_total", "total", "total_charged", "paid_at", "created_at", "items"]

    def get_items(self, obj):
        return [{"product": i.product_title, "licence": i.licence_type.name, "quantity": i.quantity, "net": str(i.net_amount),
                 "licence_key": getattr(getattr(i, "licence", None), "key", None)} for i in obj.items.select_related("licence_type")]
