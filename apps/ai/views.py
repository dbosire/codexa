from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Product, ProductFile, ProductVersion
from apps.core.utils import client_ip
from apps.dashboard.vendor import vendor_required

from . import assistant
from .client import AIError, is_available
from .package import Package


def _latest_package(product):
    v = product.versions.order_by("-created_at").first() if product else None
    pf = v and v.files.filter(kind__in=["main", "source"]).first()
    if not pf:
        return None
    with pf.file.open("rb") as fh:
        pkg = Package(fh, pf.original_name)
    return pkg if pkg.is_zip else None


@vendor_required
@require_POST
def listing_assistant(request):
    """Returns a JSON draft the vendor reviews in the form; nothing is saved here."""
    product = Product.objects.filter(pk=request.POST.get("product"), vendor=request.vendor).first()
    pkg = None
    if f := request.FILES.get("package"):
        if f.size > 200 * 1024 * 1024:
            return JsonResponse({"error": "Package too large for the assistant (200 MB max)."}, status=400)
        pkg = Package(f, f.name)
    elif product:
        pkg = _latest_package(product)
    cat = Category.objects.filter(pk=request.POST.get("category")).first()
    try:
        draft, used_ai = assistant.generate_listing(
            user=request.user, title=request.POST.get("title", "")[:150], notes=request.POST.get("notes", "")[:8000],
            category=str(cat or ""), package=pkg,
        )
    except AIError as e:
        return JsonResponse({"error": str(e)}, status=429 if "limit" in str(e).lower() else 502)
    return JsonResponse({"draft": draft, "ai": used_ai, "source": "package" if pkg else "notes"})


@vendor_required
@require_POST
def regenerate_docs(request, version_id):
    from .tasks import generate_version_docs

    v = get_object_or_404(ProductVersion, pk=version_id, product__vendor=request.vendor)
    generate_version_docs(v.pk, request.user.pk)
    v.refresh_from_db()
    messages.success(request, "Documentation generated" + (" with AI." if v.generated_docs_by_ai else " from your package (AI not configured)."))
    return redirect("dashboard:vendor_product_edit", pk=v.product_id)


@vendor_required
@require_POST
def translate(request, pk):
    product = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    langs = [lang for lang in request.POST.getlist("languages") if lang in assistant.LANGUAGE_NAMES and lang != "en"]
    done = []
    for lang in langs:
        try:
            assistant.translate_listing(user=request.user, product=product, language=lang)
            done.append(assistant.LANGUAGE_NAMES[lang])
        except AIError as e:
            messages.error(request, str(e))
            break
    if done:
        messages.success(request, f"Translated into {', '.join(done)}. Review the text below before buyers see it.")
    return redirect(f"/vendor/products/{pk}/#translations")


@vendor_required
@require_POST
def save_translation(request, pk):
    from apps.catalog.models import ProductTranslation

    product = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    lang = request.POST.get("language")
    if lang not in assistant.LANGUAGE_NAMES or lang == "en":
        raise Http404
    if request.POST.get("delete"):
        ProductTranslation.objects.filter(product=product, language=lang).delete()
    else:
        ProductTranslation.objects.update_or_create(product=product, language=lang, defaults={
            "title": request.POST.get("title", "")[:150], "short_description": request.POST.get("short_description", "")[:280],
            "description": request.POST.get("description", ""), "is_machine": False})
    messages.success(request, "Translation saved.")
    return redirect(f"/vendor/products/{pk}/#translations")


@vendor_required
@require_POST
def rerun_review(request, file_id):
    from .review import review_product_file

    pf = get_object_or_404(ProductFile, pk=file_id, version__product__vendor=request.vendor)
    r = review_product_file(pf)
    messages.success(request, f"Code review complete: score {r.score}/100." if r.score is not None else r.summary)
    return redirect("ai:code_report", file_id=pf.pk)


def code_report(request, file_id):
    pf = get_object_or_404(ProductFile.objects.select_related("version__product__vendor"), pk=file_id)
    product = pf.version.product
    if not request.user.is_authenticated or not (request.user.is_staff or product.vendor.user_id == request.user.pk):
        raise Http404
    report = getattr(pf, "code_report", None)
    return render(request, "ai/code_report.html", {"file": pf, "product": product, "report": report, "counts": report.counts() if report else {}})


def smart_search(request):
    from . import search as nl

    q = (request.GET.get("q") or "").strip()
    if not q:
        return redirect("catalog:browse")
    intent, used_ai = nl.interpret(q, ip=client_ip(request) or "")
    products, relaxed = nl.run(intent, user=request.user)
    page = Paginator(products, 24).get_page(request.GET.get("page"))
    from apps.catalog.models import SearchQuery

    SearchQuery.objects.create(term=q.lower()[:200], user=request.user if request.user.is_authenticated else None, results=len(products))
    from apps.catalog.models import Industry

    return render(request, "ai/smart_search.html", {"q": q, "intent": intent, "industry_obj": Industry.objects.filter(slug=intent.industry).first() if intent.industry else None, "used_ai": used_ai, "relaxed": relaxed, "page": page, "ai_configured": is_available()})
