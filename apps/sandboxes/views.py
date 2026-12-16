from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.forms import StyledFormMixin
from apps.catalog.models import Product
from apps.dashboard.vendor import vendor_required

from .models import SandboxConfig, SandboxSession
from .services import SandboxError, destroy, launch


@login_required
@require_POST
def launch_sandbox(request, slug):
    product = get_object_or_404(Product.objects.published(), slug=slug)
    try:
        s = launch(product, request.user, request)
    except SandboxError as e:
        messages.error(request, str(e))
        return redirect(product)
    return redirect("sandboxes:session", uid=s.uid)


@login_required
def session(request, uid):
    s = get_object_or_404(SandboxSession.objects.select_related("config__product"), uid=uid, user=request.user)
    if request.method == "POST" and request.POST.get("action") == "end" and s.status == "ready":
        destroy(s, SandboxSession.Status.TERMINATED)
        messages.info(request, "Sandbox ended.")
        return redirect(s.config.product)
    return render(request, "sandboxes/session.html", {"s": s, "product": s.config.product})


class SandboxConfigForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = SandboxConfig
        fields = ["is_enabled", "provider", "endpoint_url", "shared_url", "shared_username", "shared_password", "ttl_minutes", "max_concurrent", "instructions"]
        widgets = {"instructions": forms.Textarea(attrs={"rows": 3}), "shared_password": forms.TextInput()}

    def clean(self):
        d = super().clean()
        if d.get("is_enabled"):
            if d.get("provider") == "webhook" and not d.get("endpoint_url"):
                self.add_error("endpoint_url", "Required for the webhook provider.")
            if d.get("provider") == "shared" and not d.get("shared_url"):
                self.add_error("shared_url", "Required for a shared demo.")
        if d.get("endpoint_url"):
            from apps.api.webhooks import UnsafeURL, check_url_safe

            try:
                check_url_safe(d["endpoint_url"])
            except UnsafeURL as e:
                self.add_error("endpoint_url", str(e))
        return d


@vendor_required
def configure(request, pk):
    product = get_object_or_404(Product, pk=pk, vendor=request.vendor)
    config, _ = SandboxConfig.objects.get_or_create(product=product)
    form = SandboxConfigForm(request.POST or None, instance=config)
    if request.method == "POST":
        if request.POST.get("action") == "test" and config.is_enabled:
            try:
                s = launch(product, request.user, request)
                destroy(s, SandboxSession.Status.TERMINATED)
                messages.success(request, f"Test sandbox started at {s.url} and was shut down again.")
            except SandboxError as e:
                messages.error(request, f"Test failed: {e} ({config.sessions.first().error if config.sessions.exists() else ''})")
            return redirect("sandboxes:configure", pk=pk)
        if form.is_valid():
            form.save()
            messages.success(request, "Sandbox settings saved.")
            return redirect("sandboxes:configure", pk=pk)
    recent = config.sessions.select_related("user")[:20]
    return render(request, "sandboxes/configure.html", {"form": form, "product": product, "config": config, "recent": recent})
