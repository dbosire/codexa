from django.db.models import F

from apps.catalog.models import ProductFile, ProductVersion


class DownloadDenied(Exception):
    pass


def entitled_versions(licence):
    """Versions a licence can download: all approved versions (latest first), never withdrawn ones."""
    return licence.product.versions.filter(status=ProductVersion.Status.APPROVED).order_by("-created_at")


def check_entitlement(licence, product_file, user=None, email=None):
    if licence.status not in ("active",):
        raise DownloadDenied(f"This licence is {licence.get_status_display().lower()}. Downloads are suspended.")
    if licence.order_item_id and licence.order_item.order.status not in ("paid", "partially_refunded"):
        raise DownloadDenied("Payment for this order has not been verified.")
    if licence.subscription_id and not licence.subscription.is_active:
        raise DownloadDenied("Your membership has expired. Renew to download.")
    if user is not None and user.is_authenticated:
        if licence.customer_id and licence.customer_id != user.pk and not user.is_staff:
            raise DownloadDenied("This licence belongs to another account.")
    elif email and email.lower() != licence.buyer_email.lower():
        raise DownloadDenied("Licence does not match this email.")
    if product_file.version.product_id != licence.product_id:
        raise DownloadDenied("File does not belong to this product.")
    if product_file.version.status != ProductVersion.Status.APPROVED:
        raise DownloadDenied("This version is not available.")
    if product_file.scan_status in (ProductFile.ScanStatus.INFECTED,):
        raise DownloadDenied("This file is quarantined.")
    if not product_file.available_for(licence.licence_type):
        raise DownloadDenied("This package is not included in your licence.")
    if licence.download_limit and licence.downloads_used >= licence.download_limit:
        raise DownloadDenied("Download limit reached for this licence. Contact support.")
    return True


def record_download(licence, product_file, request, token=None):
    from apps.catalog.models import ProductStat
    from apps.catalog.models import Product
    from apps.core.utils import client_ip
    from apps.licensing.models import Licence, LicenceEvent

    from .models import DownloadLog

    rng = request.META.get("HTTP_RANGE", "")
    first_chunk = not rng or rng.startswith("bytes=0-")
    DownloadLog.objects.create(
        licence=licence, product_file=product_file, version=product_file.version.version,
        user=request.user if request.user.is_authenticated else None,
        ip_address=client_ip(request), user_agent=request.META.get("HTTP_USER_AGENT", "")[:255], bytes_range=rng[:64],
    )
    if first_chunk:
        Licence.objects.filter(pk=licence.pk).update(downloads_used=F("downloads_used") + 1)
        Product.objects.filter(pk=licence.product_id).update(download_count=F("download_count") + 1)
        ProductStat.bump(licence.product, "downloads")
        licence.log(LicenceEvent.Kind.DOWNLOADED, ip=client_ip(request), data={"file": product_file.original_name, "version": product_file.version.version})
