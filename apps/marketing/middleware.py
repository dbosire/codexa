import hashlib

from django.utils import timezone


class AffiliateTrackingMiddleware:
    """Captures ?ref=<code> into the session (consent-respecting, first-party only)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        code = request.GET.get("ref")
        if code and len(code) <= 20 and hasattr(request, "session"):
            from .models import Affiliate, AffiliateClick
            from .services import AFFILIATE_SESSION_KEY

            aff = Affiliate.objects.filter(code=code, status="approved").first()
            if aff:
                request.session[AFFILIATE_SESSION_KEY] = {"code": code, "ts": timezone.now().timestamp()}
                ip = request.META.get("REMOTE_ADDR", "")
                AffiliateClick.objects.create(
                    affiliate=aff, ip_hash=hashlib.sha256(ip.encode()).hexdigest(),
                    landing_path=request.path[:500], referrer=request.META.get("HTTP_REFERER", "")[:500],
                )
        return self.get_response(request)
