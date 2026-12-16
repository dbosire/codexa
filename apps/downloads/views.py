import mimetypes
import os
import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.http import FileResponse, Http404, HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalog.models import ProductFile
from apps.core.utils import client_ip, hash_token
from apps.licensing.models import Licence

from .models import DownloadToken
from .services import DownloadDenied, check_entitlement, record_download

RANGE_RE = re.compile(r"bytes=(\d+)-(\d*)")


@login_required
@require_POST
def request_download(request, licence_key, file_id):
    licence = get_object_or_404(Licence, key=licence_key)
    pf = get_object_or_404(ProductFile, pk=file_id)
    try:
        check_entitlement(licence, pf, user=request.user)
    except DownloadDenied as e:
        messages.error(request, str(e))
        return redirect("dashboard:downloads")
    raw = DownloadToken.issue(licence, pf, user=request.user, ip=client_ip(request))
    return redirect("downloads:serve", token=raw)


def _ranged_file_response(fh, size, content_type, filename, range_header):
    m = RANGE_RE.match(range_header or "")
    if not m:
        resp = FileResponse(fh, as_attachment=True, filename=filename, content_type=content_type)
        resp["Accept-Ranges"] = "bytes"
        return resp
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else size - 1
    if start >= size or end < start:
        resp = HttpResponse(status=416)
        resp["Content-Range"] = f"bytes */{size}"
        return resp
    end = min(end, size - 1)
    length = end - start + 1
    fh.seek(start)

    def stream(remaining=length, chunk=1024 * 1024):
        while remaining > 0:
            data = fh.read(min(chunk, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data
        fh.close()

    resp = StreamingHttpResponse(stream(), status=206, content_type=content_type)
    resp["Content-Length"] = str(length)
    resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Accept-Ranges"] = "bytes"
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


def serve(request, token):
    """Serve via Django (dev, supports Range/resume), nginx X-Accel-Redirect, or S3 presigned URL."""
    dt = DownloadToken.objects.select_related("licence", "product_file__version").filter(token_hash=hash_token(token)).first()
    if not dt or not dt.is_valid:
        raise Http404("Download link expired. Please request a new one from your downloads page.")
    try:
        check_entitlement(dt.licence, dt.product_file, user=request.user if request.user.is_authenticated else None)
    except DownloadDenied as e:
        return HttpResponse(str(e), status=403)
    DownloadToken.objects.filter(pk=dt.pk).update(uses=F("uses") + 1)
    pf = dt.product_file
    record_download(dt.licence, pf, request)
    filename = pf.original_name
    backend = settings.DOWNLOAD_BACKEND
    if backend == "s3":
        url = pf.file.storage.url(pf.file.name, parameters={"ResponseContentDisposition": f'attachment; filename="{filename}"'}, expire=300)
        return HttpResponseRedirect(url)
    if backend == "x-accel":
        resp = HttpResponse()
        resp["X-Accel-Redirect"] = settings.X_ACCEL_PREFIX + pf.file.name
        resp["Content-Disposition"] = f'attachment; filename="{filename}"'
        resp["Content-Type"] = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return resp
    if backend == "x-sendfile":  # Apache mod_xsendfile
        resp = HttpResponse()
        resp["X-Sendfile"] = pf.file.path
        resp["Content-Disposition"] = f'attachment; filename="{filename}"'
        resp["Content-Type"] = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return resp
    path = pf.file.path
    if not os.path.exists(path):
        raise Http404("File missing from storage.")
    ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    resp = _ranged_file_response(open(path, "rb"), os.path.getsize(path), ctype, filename, request.META.get("HTTP_RANGE"))
    resp["X-Content-SHA256"] = pf.sha256
    resp["Cache-Control"] = "private, no-store"
    return resp


def licence_certificate(request, licence_key):
    from django.shortcuts import render

    licence = get_object_or_404(Licence.objects.select_related("product", "licence_type", "order_item__order", "product__vendor"), key=licence_key)
    if not request.user.is_authenticated or (licence.customer_id != request.user.pk and not request.user.is_staff):
        raise Http404
    return render(request, "downloads/certificate.html", {"licence": licence})
