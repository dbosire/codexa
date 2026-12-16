"""Public REST API v1.

Auth: session (browser) or API key (`Authorization: Bearer cdx_xxx.secret`). Rate limited per scope.
"""
from django.shortcuts import get_object_or_404, render
from rest_framework import generics, permissions, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.catalog import search as search_engine
from apps.catalog.models import Category, Product, ProductFile
from apps.core.utils import client_ip
from apps.downloads.models import DownloadToken
from apps.downloads.services import DownloadDenied, check_entitlement
from apps.licensing import services as licensing
from apps.licensing.models import Licence
from apps.orders.models import Order, OrderItem

from .authentication import HasScope
from .models import APIRequestLog
from .serializers import (
    CategorySerializer, OrderSerializer, ProductDetailSerializer, ProductListSerializer, SaleSerializer, VendorProductSerializer,
)


class LoggedMixin:
    def finalize_response(self, request, response, *args, **kwargs):
        resp = super().finalize_response(request, response, *args, **kwargs)
        try:
            from .models import APIKey

            APIRequestLog.objects.create(
                key=request.auth if isinstance(request.auth, APIKey) else None,
                user=request.user if request.user and request.user.is_authenticated else None,
                method=request.method, path=request.path[:300], status_code=resp.status_code, ip_address=client_ip(request),
            )
        except Exception:  # noqa: BLE001
            pass
        return resp


class CategoryList(LoggedMixin, generics.ListAPIView):
    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None


class ProductList(LoggedMixin, generics.ListAPIView):
    """GET /api/v1/products/?q=&category=&min_price=&max_price=&rating=&frameworks=&sort=popular"""

    serializer_class = ProductListSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        return search_engine.search(self.request.query_params, user=self.request.user, log=bool(self.request.query_params.get("q")))


class ProductDetail(LoggedMixin, generics.RetrieveAPIView):
    serializer_class = ProductDetailSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"

    def get_queryset(self):
        return Product.objects.published()


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def autocomplete(request, version):
    return Response({"results": search_engine.autocomplete(request.query_params.get("q", ""))})


class LicenceBase(LoggedMixin, APIView):
    permission_classes = [HasScope]
    required_scope = "licences:verify"
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "licence"

    def vendor_scope(self, request):
        """Vendors' API keys may only verify licences for their own products (Envato-style author API)."""
        if request.user.is_staff:
            return None
        return getattr(request.user, "vendor_profile", None) or False


class LicenceVerify(LicenceBase):
    """POST {purchase_code|licence_key, domain?} → licence status. For authors to validate inside their software."""

    def post(self, request, version):
        vendor = self.vendor_scope(request)
        if vendor is False:
            return Response({"error": "vendor_account_required"}, status=403)
        code = request.data.get("purchase_code") or request.data.get("licence_key")
        payload, code_status = licensing.verify(code, vendor=vendor, domain=request.data.get("domain", ""), ip=client_ip(request))
        return Response(payload, status=code_status)


class LicenceActivate(LicenceBase):
    """POST {purchase_code, domain, instance_id?}. Called from the buyer's install via the author's software."""

    def post(self, request, version):
        vendor = self.vendor_scope(request)
        if vendor is False:
            return Response({"error": "vendor_account_required"}, status=403)
        payload, code_status = licensing.activate(
            request.data.get("purchase_code") or request.data.get("licence_key"), domain=request.data.get("domain", ""),
            instance_id=request.data.get("instance_id", ""), ip=client_ip(request), vendor=vendor,
        )
        return Response(payload, status=code_status)


class LicenceDeactivate(LicenceBase):
    def post(self, request, version):
        vendor = self.vendor_scope(request)
        if vendor is False:
            return Response({"error": "vendor_account_required"}, status=403)
        lic = licensing.find_licence(request.data.get("purchase_code") or request.data.get("licence_key"))
        if lic and vendor and lic.product.vendor_id != vendor.pk:
            return Response({"error": "licence_not_found"}, status=404)
        payload, code_status = licensing.deactivate(
            request.data.get("purchase_code") or request.data.get("licence_key"), domain=request.data.get("domain", ""),
            instance_id=request.data.get("instance_id", ""), ip=client_ip(request), actor=request.user,
        )
        return Response(payload, status=code_status)


class MeteringAuthorize(LicenceBase):
    """POST {api_key, units?} - vendors call this from their hosted API before serving a buyer's request."""

    throttle_scope = "webhook"  # high-volume scope (600/min per key); quotas are enforced per licence

    def post(self, request, version):
        from apps.licensing.metering import authorize

        vendor = self.vendor_scope(request)
        if vendor is False:
            return Response({"error": "vendor_account_required"}, status=403)
        payload, code = authorize(request.data.get("api_key") or request.data.get("purchase_code"), vendor, request.data.get("units", 1))
        return Response(payload, status=code)


class MeteringUsage(LicenceBase):
    """GET ?api_key= - usage for one key (vendor) - or the buyer's own API licences when called by the buyer."""

    def get(self, request, version):
        from apps.licensing.metering import usage_summary
        from apps.licensing.services import find_licence

        code = request.query_params.get("api_key")
        lic = find_licence(code) if code else None
        if not lic:
            return Response({"error": "licence_not_found"}, status=404)
        vendor = getattr(request.user, "vendor_profile", None)
        if not (request.user.is_staff or lic.customer_id == request.user.pk or (vendor and lic.product.vendor_id == vendor.pk)):
            return Response({"error": "licence_not_found"}, status=404)
        return Response({"plan": lic.licence_type.name, "quota": lic.monthly_quota, "rate_limit_per_minute": lic.rate_limit_per_minute,
                         "used_this_month": lic.usage_this_month(), "history": usage_summary(lic)})


class CompatibilityCheck(LoggedMixin, APIView):
    """GET /products/<slug>/compatibility/?php=8.3&laravel=11.2"""

    permission_classes = [permissions.AllowAny]

    def get(self, request, version, slug):
        from apps.catalog.compat import TECH_LABELS, check

        product = get_object_or_404(Product.objects.published(), slug=slug)
        declared = [{"technology": c.technology, "label": c.get_technology_display(), "constraint": c.constraint, "tested_up_to": c.tested_up_to}
                    for c in product.compatibility.all()]
        results = {}
        for tech, ver in request.query_params.items():
            if tech in TECH_LABELS and ver:
                r = check(product, tech, ver[:20])
                results[tech] = {"status": r["status"], "message": r["message"]}
        return Response({"product": product.slug, "declared": declared, "results": results})


class OrderVerify(LoggedMixin, APIView):
    """GET /orders/<number>/ - buyers see their orders; vendors see orders containing their items."""

    permission_classes = [HasScope]
    required_scope = "orders:read"

    def get(self, request, version, number):
        order = get_object_or_404(Order, number=number)
        vp = getattr(request.user, "vendor_profile", None)
        if order.user_id == request.user.pk or request.user.is_staff:
            return Response(OrderSerializer(order).data)
        if vp and order.items.filter(vendor=vp).exists():
            items = order.items.filter(vendor=vp)
            return Response({"number": order.number, "status": order.status, "paid_at": order.paid_at, "items": SaleSerializer(items, many=True).data})
        return Response({"error": "not_found"}, status=404)


class MyOrders(LoggedMixin, generics.ListAPIView):
    serializer_class = OrderSerializer
    permission_classes = [HasScope]
    required_scope = "orders:read"

    def get_queryset(self):
        return self.request.user.orders.filter(status__in=["paid", "partially_refunded", "refunded"])


class DownloadAuthorize(LoggedMixin, APIView):
    """POST {licence_key, file_id?} → short-lived download URL for the latest eligible file."""

    permission_classes = [HasScope]
    required_scope = "downloads:authorize"

    def post(self, request, version):
        lic = get_object_or_404(Licence, key=request.data.get("licence_key"), customer=request.user)
        v = lic.product.current_version
        if not v:
            return Response({"error": "no_files"}, status=404)
        pf = v.files.filter(pk=request.data.get("file_id")).first() if request.data.get("file_id") else v.files.filter(kind="main").first()
        if not pf:
            return Response({"error": "file_not_found"}, status=404)
        try:
            check_entitlement(lic, pf, user=request.user)
        except DownloadDenied as e:
            return Response({"error": str(e)}, status=403)
        raw = DownloadToken.issue(lic, pf, user=request.user, ip=client_ip(request))
        return Response({"url": request.build_absolute_uri(f"/downloads/file/{raw}/"), "file": pf.original_name, "size": pf.size, "sha256": pf.sha256, "version": v.version})


class VendorProducts(LoggedMixin, generics.ListAPIView):
    serializer_class = VendorProductSerializer
    permission_classes = [HasScope]
    required_scope = "vendor:write"

    def get_queryset(self):
        return Product.objects.filter(vendor__user=self.request.user)


class VendorProductUpdate(LoggedMixin, generics.RetrieveUpdateAPIView):
    """PATCH price / sale_price / sales_enabled."""

    serializer_class = VendorProductSerializer
    permission_classes = [HasScope]
    required_scope = "vendor:write"
    http_method_names = ["get", "patch"]

    def get_queryset(self):
        return Product.objects.filter(vendor__user=self.request.user)


class VendorSales(LoggedMixin, generics.ListAPIView):
    serializer_class = SaleSerializer
    permission_classes = [HasScope]
    required_scope = "orders:read"

    def get_queryset(self):
        return OrderItem.objects.filter(vendor__user=self.request.user).exclude(order__status__in=["pending", "failed", "cancelled"]).select_related("order", "licence_type").order_by("-created_at")


def docs(request):
    return render(request, "api/docs.html")
