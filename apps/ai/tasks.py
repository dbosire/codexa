from celery import shared_task


@shared_task
def review_package(product_file_id):
    from apps.catalog.models import ProductFile

    from .review import review_product_file

    pf = ProductFile.objects.select_related("version__product").filter(pk=product_file_id).first()
    if pf and pf.kind in ("main", "source", "installer"):
        return review_product_file(pf).score


@shared_task
def generate_version_docs(version_id, user_id=None):
    from apps.accounts.models import User
    from apps.catalog.models import ProductVersion

    from .assistant import generate_docs
    from .package import Package

    v = ProductVersion.objects.select_related("product").filter(pk=version_id).first()
    pf = v and v.files.filter(kind__in=["main", "source"]).first()
    if not pf:
        return
    with pf.file.open("rb") as fh:
        pkg = Package(fh, pf.original_name)
    if not pkg.is_zip:
        return
    user = User.objects.filter(pk=user_id).first() if user_id else None
    md, steps, used_ai = generate_docs(user=user, product=v.product, package=pkg)
    v.generated_docs, v.generated_docs_by_ai = md, used_ai
    v.save(update_fields=["generated_docs", "generated_docs_by_ai"])
    p = v.product
    if not p.installation_instructions.strip():
        p.installation_instructions = "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
        p.save(update_fields=["installation_instructions"])
