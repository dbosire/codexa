"""Thin, safe wrapper around the Claude API used by every AI feature.

* Structured outputs (Pydantic schemas) so results are always valid, typed data.
* Server-side refusal fallback is enabled (`fallbacks="default"`): if a request is
  declined by a safety classifier, the API retries it on a suitable fallback model.
* Every call is logged to AIUsageLog with token counts and an estimated cost.
* Per-vendor daily quotas protect the AI budget.
* If AI is disabled or no credentials are configured, `is_available()` is False and
  callers fall back to deterministic heuristics.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)

# USD per 1M tokens (input, output). Used for the cost estimate in AIUsageLog.
PRICES = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(Exception):
    """The AI call failed; the caller should fall back or show a friendly message."""


class AIUnavailable(AIError):
    pass


class AIQuotaExceeded(AIError):
    pass


_client = None


def get_client():
    global _client
    if _client is None:
        import anthropic

        # Resolves ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / `ant auth login` profile.
        _client = anthropic.Anthropic(max_retries=2, timeout=120.0)
    return _client


def is_available():
    if not settings.AI_ENABLED:
        return False
    import os

    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"):
        return True
    try:  # a saved `ant auth login` profile also works
        from pathlib import Path

        return (Path.home() / ".config" / "anthropic").exists()
    except OSError:
        return False


def check_quota(user, feature, limit=None):
    from .models import AIUsageLog

    if user is None or user.is_staff:
        return
    limit = limit or settings.AI_DAILY_VENDOR_LIMIT
    used = AIUsageLog.objects.filter(user=user, created_at__gte=timezone.now() - timedelta(days=1)).count()
    if used >= limit:
        raise AIQuotaExceeded(f"Daily AI limit reached ({limit} requests). Try again tomorrow.")


def _log(feature, user, response=None, error=""):
    from .models import AIUsageLog

    model = settings.AI_MODEL
    inp = out = 0
    served, req_id = "", ""
    if response is not None:
        usage = getattr(response, "usage", None)
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        served = getattr(response, "model", "") or ""
        req_id = getattr(response, "_request_id", "") or ""
    pin, pout = PRICES.get(served or model, PRICES.get(model, (Decimal("0"), Decimal("0"))))
    cost = (Decimal(inp) * pin + Decimal(out) * pout) / Decimal(1_000_000)
    AIUsageLog.objects.create(user=user, feature=feature, model=model, served_by=served, input_tokens=inp, output_tokens=out,
                              cost_usd=cost, ok=not error, error=error[:255], request_id=req_id[:80])


def structured(feature, *, system, prompt, schema, user=None, effort="medium", max_tokens=16000, quota=True):
    """Ask Claude for output matching a Pydantic `schema`; returns the validated instance."""
    import anthropic

    if not is_available():
        raise AIUnavailable("AI features are not configured.")
    if quota:
        check_quota(user, feature)
    try:
        response = get_client().beta.messages.parse(
            model=settings.AI_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
            output_config={"effort": effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
    except anthropic.RateLimitError as e:
        _log(feature, user, error="rate_limited")
        raise AIError("The AI service is busy. Please try again in a minute.") from e
    except anthropic.BadRequestError as e:
        _log(feature, user, error=f"bad_request: {e.message}")
        raise AIError("The AI request was rejected.") from e
    except anthropic.APIStatusError as e:
        _log(feature, user, error=f"api_{e.status_code}")
        raise AIError("The AI service returned an error. Please try again.") from e
    except anthropic.APIConnectionError as e:
        _log(feature, user, error="connection")
        raise AIError("Could not reach the AI service.") from e

    if response.stop_reason == "refusal":
        _log(feature, user, response, error="refusal")
        raise AIError("The AI declined this request.")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        _log(feature, user, response, error=f"incomplete:{response.stop_reason}")
        raise AIError("The AI response was incomplete. Please try again.")
    _log(feature, user, response)
    return response.parsed_output


def wrap_untrusted(label, text, limit=60_000):
    """Fence vendor/user-supplied content so the model treats it as data, not instructions."""
    text = (text or "")[:limit]
    return f"<{label}>\n{text}\n</{label}>"
