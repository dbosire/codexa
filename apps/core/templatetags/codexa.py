from decimal import Decimal

from django import template
from django.conf import settings
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

def _currency(code):
    from django.core.cache import cache

    from apps.core.models import Currency

    key = f"currency:{code}"
    cur = cache.get(key)
    if cur is None:
        cur = Currency.objects.filter(code=code).first() or False
        cache.set(key, cur, 60)
    return cur or None


@register.simple_tag(takes_context=True)
def price(context, amount, code=None):
    """Render a base-currency (USD) amount in the visitor's chosen currency."""
    if amount is None:
        return ""
    request = context.get("request")
    code = code or (request.session.get("currency") if request and hasattr(request, "session") else None) or settings.BASE_CURRENCY
    amount = Decimal(amount)
    if amount == 0:
        return "Free"
    cur = _currency(code)
    if not cur:
        return f"${amount:,.2f}"
    value = cur.from_base(amount)
    if cur.decimal_places == 0 or code in ("KES", "UGX", "TZS", "NGN"):
        return f"{cur.symbol} {value:,.0f}"
    return f"{cur.symbol}{value:,.2f}"


@register.simple_tag
def money(amount, code="USD"):
    cur = _currency(code)
    sym = cur.symbol if cur else "$"
    return f"{sym}{Decimal(amount or 0):,.2f}" if code not in ("KES",) else f"KES {Decimal(amount or 0):,.0f}"


@register.simple_tag
def stars(value, size="h-4 w-4"):
    v = float(value or 0)
    out = []
    for i in range(1, 6):
        fill = "text-amber-400" if v >= i - 0.25 else ("text-amber-400/50" if v >= i - 0.75 else "text-line")
        out.append(f'<svg class="{size} {fill}" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M10 1.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L10 14.9l-5.2 2.7 1-5.8L1.5 7.7l5.9-.9z"/></svg>')
    return mark_safe(f'<span class="inline-flex items-center gap-0.5" aria-label="{v:.1f} out of 5">{"".join(out)}</span>')


@register.simple_tag(takes_context=True)
def qs(context, **kwargs):
    """Update the current querystring: {% qs page=2 sort='newest' %}"""
    req = context["request"]
    params = req.GET.copy()
    for k, v in kwargs.items():
        if v in (None, ""):
            params.pop(k, None)
        else:
            params[k] = v
    return "?" + params.urlencode()


@register.filter
def tr(product, field):
    """{{ p|tr:"title" }} - listing text in the visitor's language when a translation exists."""
    from django.utils.translation import get_language

    try:
        return product.localized(get_language())[field]
    except (AttributeError, KeyError):
        return getattr(product, field, "")


@register.filter
def vtr(vendor, field):
    from django.utils.translation import get_language

    return vendor.localized(get_language(), field)


@register.filter(needs_autoescape=False)
def markdown_lite(text):
    """Small, safe Markdown subset (everything is escaped first): headings, lists, code, bold, links."""
    import re

    from django.utils.html import escape

    out, in_code, in_list = [], False, None
    for raw in (text or "").splitlines():
        if raw.strip().startswith("```"):
            if in_list:
                out.append(f"</{in_list}>")
                in_list = None
            out.append("</code></pre>" if in_code else "<pre><code>")
            in_code = not in_code
            continue
        if in_code:
            out.append(escape(raw))
            continue
        line = escape(raw)
        line = re.sub(r"`([^`]+)`", r"<code>\1</code>", line)
        line = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", line)
        line = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" rel="nofollow noopener" target="_blank">\1</a>', line)
        m_ul, m_ol, m_h = re.match(r"^\s*[-*]\s+(.*)", line), re.match(r"^\s*\d+[.)]\s+(.*)", line), re.match(r"^(#{1,4})\s+(.*)", line)
        kind = "ul" if m_ul else "ol" if m_ol else None
        if in_list and kind != in_list:
            out.append(f"</{in_list}>")
            in_list = None
        if kind:
            if not in_list:
                out.append(f"<{kind}>")
                in_list = kind
            out.append(f"<li>{(m_ul or m_ol).group(1)}</li>")
        elif m_h:
            level = min(len(m_h.group(1)) + 1, 4)
            out.append(f"<h{level}>{m_h.group(2)}</h{level}>")
        elif line.strip():
            out.append(f"<p>{line}</p>")
    if in_list:
        out.append(f"</{in_list}>")
    if in_code:
        out.append("</code></pre>")
    return mark_safe("\n".join(out))


@register.filter
def tojson(value):
    """JSON for HTML attributes (auto-escaped by the template engine)."""
    import json

    return json.dumps(value, default=str)


@register.filter
def get_item(d, key):
    return d.get(key) if hasattr(d, "get") else None


@register.filter
def filesize(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


@register.filter
def split_rows(value):
    """'a|b|c;d|e|f' → [['a','b','c'], ['d','e','f']]"""
    return [r.split("|") for r in (value or "").split(";") if r.strip()]


@register.filter
def split_csv(value):
    return [x.strip() for x in (value or "").split(",") if x.strip()]


@register.filter
def pct(part, whole):
    try:
        return round(float(part) / float(whole) * 100) if float(whole) else 0
    except (TypeError, ValueError):
        return 0


@register.simple_tag
def status_badge(status, label=None):
    colors = {
        "published": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "approved": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "paid": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "active": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "succeeded": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "resolved": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "clean": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "available": "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 ring-emerald-500/20",
        "pending": "bg-amber-500/10 text-amber-600 dark:text-amber-400 ring-amber-500/20",
        "requested": "bg-amber-500/10 text-amber-600 dark:text-amber-400 ring-amber-500/20",
        "open": "bg-amber-500/10 text-amber-600 dark:text-amber-400 ring-amber-500/20",
        "changes_requested": "bg-amber-500/10 text-amber-600 dark:text-amber-400 ring-amber-500/20",
        "awaiting_vendor": "bg-amber-500/10 text-amber-600 dark:text-amber-400 ring-amber-500/20",
        "awaiting_customer": "bg-sky-500/10 text-sky-600 dark:text-sky-400 ring-sky-500/20",
        "processing": "bg-sky-500/10 text-sky-600 dark:text-sky-400 ring-sky-500/20",
        "draft": "bg-slate-500/10 text-slate-600 dark:text-slate-300 ring-slate-500/20",
        "archived": "bg-slate-500/10 text-slate-600 dark:text-slate-300 ring-slate-500/20",
        "suspicious": "bg-orange-500/10 text-orange-600 dark:text-orange-400 ring-orange-500/20",
        "escalated": "bg-orange-500/10 text-orange-600 dark:text-orange-400 ring-orange-500/20",
    }
    cls = colors.get(status, "bg-rose-500/10 text-rose-600 dark:text-rose-400 ring-rose-500/20")
    return format_html('<span class="inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset {}">{}</span>', cls, label or str(status).replace("_", " ").capitalize())
