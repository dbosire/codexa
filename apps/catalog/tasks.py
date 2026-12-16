from io import BytesIO

from celery import shared_task
from django.core.files.base import ContentFile


@shared_task
def scan_file(product_file_id):
    from .models import ProductFile
    from .scanning import scan_product_file

    pf = ProductFile.objects.filter(pk=product_file_id).first()
    if pf:
        return scan_product_file(pf)


CARD_SIZE = (1200, 800)  # 3:2, crisp on high-density screens


def card_image_from_upload(upload):
    """Centre-crop a vendor's upload to 3:2 and re-encode as WebP (strips metadata)."""
    from PIL import Image, ImageOps

    upload.seek(0)
    img = Image.open(upload)
    img = ImageOps.exif_transpose(img).convert("RGB")
    target = CARD_SIZE if img.width >= CARD_SIZE[0] else (img.width, int(img.width * 2 / 3))
    card = ImageOps.fit(img, target, Image.LANCZOS, centering=(0.5, 0.45))
    buf = BytesIO()
    card.save(buf, "WEBP", quality=88, method=6)
    return ContentFile(buf.getvalue())


def default_artwork(product):
    from apps.core.demo_art import render

    cat = product.primary_category
    label = (cat.parent or cat).name if cat else ""
    return ContentFile(render(product.title, product.pk, (900, 600), label))


@shared_task
def generate_thumbnail(product_id, force=False):
    """Give items without a vendor card image the Codexa default artwork (title + category).

    Re-renders it when `force` is set (e.g. the title or category changed). Never touches an uploaded card image."""
    from .models import Product

    p = Product.objects.select_related("primary_category__parent").filter(pk=product_id).first()
    if not p or (p.thumbnail and not p.cover_is_generated) or (p.thumbnail and not force):
        return
    old = p.thumbnail.name if p.thumbnail else None
    p.thumbnail.save(f"{p.slug}-card.webp", default_artwork(p), save=False)
    p.cover_is_generated = True
    p.save(update_fields=["thumbnail", "cover_is_generated"])
    if old and old != p.thumbnail.name:
        p.thumbnail.storage.delete(old)


@shared_task
def refresh_trending():
    from .search import refresh_trending_scores

    refresh_trending_scores()


@shared_task
def notify_buyers_of_update(version_id):
    from apps.licensing.models import Licence
    from apps.messaging.services import notify

    from .models import ProductVersion

    v = ProductVersion.objects.select_related("product").get(pk=version_id)
    users = (
        Licence.objects.filter(product=v.product, status=Licence.Status.ACTIVE, customer__isnull=False)
        .values_list("customer", flat=True).distinct()
    )
    from apps.accounts.models import User

    key = "product_security_update" if v.release_type == "security" or v.is_urgent else "product_updated"
    for user in User.objects.filter(pk__in=list(users)):
        notify(user, key, {"product": v.product, "version": v}, url=f"/account/downloads/", sms=v.is_urgent)
