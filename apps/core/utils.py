import hashlib
import secrets
import string
from decimal import ROUND_HALF_UP, Decimal

import nh3
from django.utils import timezone

TWO = Decimal("0.01")


def money(value):
    return Decimal(value or 0).quantize(TWO, rounding=ROUND_HALF_UP)


def client_ip(request):
    if request is None:
        return None
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def random_code(length=10, alphabet=string.ascii_uppercase + string.digits):
    return "".join(secrets.choice(alphabet) for _ in range(length))


def sha256_file(fileobj, chunk=1024 * 1024):
    h = hashlib.sha256()
    fileobj.seek(0)
    for block in iter(lambda: fileobj.read(chunk), b""):
        h.update(block)
    fileobj.seek(0)
    return h.hexdigest()


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "s", "a", "ul", "ol", "li", "h2", "h3", "h4",
    "blockquote", "code", "pre", "hr", "img", "table", "thead", "tbody", "tr", "th", "td", "span",
}
ALLOWED_ATTRS = {"a": {"href", "title", "target"}, "img": {"src", "alt", "title"}, "span": {"class"}, "code": {"class"}}


def sanitize_html(html):
    """Strip dangerous markup from vendor-supplied rich text (prevents stored XSS)."""
    return nh3.clean(html or "", tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS, link_rel="noopener noreferrer nofollow")


def audit(action, *, request=None, actor=None, target=None, **data):
    from .models import AuditLog

    if actor is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        actor = request.user
    AuditLog.objects.create(
        actor=actor,
        action=action,
        target_type=target._meta.label if target is not None else "",
        target_id=str(target.pk) if target is not None else "",
        target_repr=str(target)[:255] if target is not None else "",
        ip_address=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:255] if request else ""),
        data={k: (str(v) if not isinstance(v, (int, float, bool, type(None), list, dict)) else v) for k, v in data.items()},
    )


def make_reference(prefix):
    return f"{prefix}-{timezone.now():%y%m%d}-{random_code(6)}"
