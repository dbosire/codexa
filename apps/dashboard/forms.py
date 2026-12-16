from django import forms
from django.conf import settings

from apps.accounts.forms import StyledFormMixin
from apps.catalog.models import Bundle, Category, Product, ProductVersion, Tag
from apps.licensing.models import LicenceType
from apps.marketing.models import Coupon


class ProductForm(StyledFormMixin, forms.ModelForm):
    tag_names = forms.CharField(required=False, label="Tags", help_text="Comma separated, max 15")
    extra_categories = forms.ModelMultipleChoiceField(queryset=Category.objects.filter(is_active=True), required=False, label="Additional categories", widget=forms.SelectMultiple(attrs={"size": 6}))

    class Meta:
        model = Product
        fields = [
            "kind", "api_base_url", "openapi_url", "item_type", "industries", "host_platform",
            "deployment", "modules", "user_roles", "includes_admin_panel", "includes_mobile_app", "includes_source_code",
            "white_label", "multi_tenant", "demo_logins", "installation_price", "customization_available",
            "title", "short_description", "description", "primary_category", "keywords",
            "thumbnail", "preview_image", "video_url", "demo_url", "documentation_url",
            "is_free", "price", "sale_price", "sale_ends_at",
            "features", "requirements", "compatible_with", "languages", "frameworks", "platforms", "dependencies",
            "installation_instructions", "support_months", "support_extension_months", "support_extension_percent", "support_renewal_percent", "support_terms",
            "seo_title", "seo_description",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 10, "data-rich": "1"}),
            "features": forms.Textarea(attrs={"rows": 5}),
            "requirements": forms.Textarea(attrs={"rows": 4}),
            "dependencies": forms.Textarea(attrs={"rows": 3}),
            "installation_instructions": forms.Textarea(attrs={"rows": 5}),
            "support_terms": forms.Textarea(attrs={"rows": 3}),
            "sale_ends_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "industries": forms.CheckboxSelectMultiple,
            "modules": forms.Textarea(attrs={"rows": 6, "placeholder": "Admissions - enrolment, transfers, alumni\nFees - invoices, M-Pesa, balances"}),
            "user_roles": forms.Textarea(attrs={"rows": 4, "placeholder": "Admin\nTeacher\nParent"}),
            "demo_logins": forms.Textarea(attrs={"rows": 3, "placeholder": "Admin - admin@demo.test / demo1234"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["primary_category"].queryset = Category.objects.filter(is_active=True)
        self.fields["item_type"].help_text = "Leave blank to use the category's default"
        self.fields["industries"].required = False
        if self.instance.pk:
            self.fields["tag_names"].initial = ", ".join(self.instance.tags.values_list("name", flat=True))
            self.fields["extra_categories"].initial = self.instance.categories.all()

    def clean(self):
        data = super().clean()
        if not data.get("is_free") and (data.get("price") or 0) <= 0:
            self.add_error("price", "Paid items need a price greater than zero.")
        cat = data.get("primary_category")
        if cat and cat.requires_live_demo and not data.get("demo_url"):
            self.add_error("demo_url", f"{cat.name} items require a live demo URL.")
        if cat and cat.requires_documentation and not (data.get("documentation_url") or data.get("installation_instructions")):
            self.add_error("installation_instructions", f"{cat.name} items require documentation or installation instructions.")
        if data.get("sale_price") and data.get("price") and data["sale_price"] >= data["price"]:
            self.add_error("sale_price", "Sale price must be lower than the regular price.")
        item_type = data.get("item_type") or (cat.effective_item_type() if cat else "")
        if item_type == "system":
            if len([m for m in (data.get("modules") or "").splitlines() if m.strip()]) < 3:
                self.add_error("modules", "Complete systems must list at least 3 modules so buyers know what's included.")
            if not data.get("deployment"):
                self.add_error("deployment", "Tell buyers whether they install it or you host it.")
            if not data.get("includes_admin_panel") and not data.get("user_roles"):
                self.add_error("user_roles", "List the user roles (or tick 'admin panel').")
        if item_type == "plugin" and not data.get("host_platform"):
            self.add_error("host_platform", "Which platform does the plugin extend? e.g. WordPress, WooCommerce, Laravel.")
        inds = data.get("industries")
        if inds is not None and inds.count() > 4:
            self.add_error("industries", "Choose up to 4 industries.")
        if data.get("kind") == "api" and not (data.get("api_base_url") or data.get("documentation_url") or data.get("openapi_url")):
            self.add_error("api_base_url", "Hosted APIs need a base URL, OpenAPI spec or documentation link.")
        return data

    def save_m2m_extra(self, product):
        names = [n.strip()[:50] for n in (self.cleaned_data.get("tag_names") or "").split(",") if n.strip()][:15]
        tags = []
        for n in names:
            t = Tag.objects.filter(name__iexact=n).first() or Tag.objects.create(name=n)
            tags.append(t)
        product.tags.set(tags)
        product.categories.set(self.cleaned_data.get("extra_categories") or [])

    def clean_thumbnail(self):
        """Card image: JPG/PNG/WebP, ≤5 MB, at least 600×400. It is centre-cropped to 3:2 on save."""
        from django.core.files.uploadedfile import UploadedFile
        from PIL import Image, UnidentifiedImageError

        f = self.cleaned_data.get("thumbnail")
        if not isinstance(f, UploadedFile):
            return f  # unchanged, or cleared (False) to use the default artwork

        if f.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The card image must be 5 MB or smaller.")
        try:
            f.seek(0)
            img = Image.open(f)
            fmt, (w, h) = img.format, img.size
            img.verify()
        except (UnidentifiedImageError, OSError, ValueError):
            raise forms.ValidationError("Upload a JPG, PNG or WebP image.")
        if fmt not in ("JPEG", "PNG", "WEBP"):
            raise forms.ValidationError("Upload a JPG, PNG or WebP image.")
        if w < 600 or h < 400:
            raise forms.ValidationError(f"Your image is {w}×{h}. Use at least 600×400 (1200×800 recommended).")
        f.seek(0)
        return f

    def _support_percent(self, name):
        v = self.cleaned_data.get(name)
        if v is not None and not (0 < v <= 200):
            raise forms.ValidationError("Use a percentage between 1 and 200, or leave empty for the Codexa default.")
        return v

    def clean_support_extension_percent(self):
        return self._support_percent("support_extension_percent")

    def clean_support_renewal_percent(self):
        return self._support_percent("support_renewal_percent")

    def clean_support_extension_months(self):
        v = self.cleaned_data.get("support_extension_months") or 0
        if v > 24:
            raise forms.ValidationError("At most 24 months per extension.")
        return v


class VersionForm(StyledFormMixin, forms.ModelForm):
    main_file = forms.FileField(required=False, help_text="Main download package (ZIP recommended)")
    docs_file = forms.FileField(required=False, label="Documentation (optional)")
    upload_token = forms.CharField(required=False, widget=forms.HiddenInput, help_text="Set by resumable uploader for large files")

    class Meta:
        model = ProductVersion
        fields = ["version", "release_type", "release_notes", "compatibility_notes", "is_urgent"]
        widgets = {"release_notes": forms.Textarea(attrs={"rows": 5}), "compatibility_notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, product=None, **kwargs):
        self.product = product
        super().__init__(*args, **kwargs)

    def clean_version(self):
        v = self.cleaned_data["version"].strip().lstrip("vV")
        if self.product and self.product.versions.filter(version=v).exists():
            raise forms.ValidationError("This version number already exists.")
        return v

    def clean(self):
        data = super().clean()
        if not data.get("main_file") and not data.get("upload_token"):
            self.add_error("main_file", "Upload the main package.")
        f = data.get("main_file")
        if f and self.product:
            ext = f.name.rsplit(".", 1)[-1].lower()
            allowed = self.product.primary_category.allowed_extension_list()
            if ext not in allowed:
                self.add_error("main_file", f".{ext} files are not accepted in this category. Allowed: {', '.join(allowed)}")
            if f.size > settings.MAX_PRODUCT_FILE_SIZE:
                self.add_error("main_file", "File is too large.")
        return data


class LicenceOptionsForm(forms.Form):
    def __init__(self, *args, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.product = product
        existing = {o.licence_type_id: o for o in product.licence_options_set.all()}
        for lt in LicenceType.objects.filter(is_active=True):
            o = existing.get(lt.pk)
            self.fields[f"enabled_{lt.pk}"] = forms.BooleanField(required=False, initial=o.is_enabled if o else lt.is_default, label=lt.name)
            self.fields[f"price_{lt.pk}"] = forms.DecimalField(required=False, min_value=0, decimal_places=2, initial=o.price if o else None, label=f"{lt.name} price (blank = ×{lt.price_multiplier})")
            if product.kind == "api":
                self.fields[f"quota_{lt.pk}"] = forms.IntegerField(required=False, min_value=1, initial=o.monthly_quota if o else None, label="Calls / month (blank = unlimited)")
                self.fields[f"rate_{lt.pk}"] = forms.IntegerField(required=False, min_value=1, initial=o.rate_limit_per_minute if o else None, label="Rate limit / minute")
        for f in self.fields.values():
            f.widget.attrs.setdefault("class", "h-4 w-4 accent-brand" if isinstance(f, forms.BooleanField) else "w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm")

    def save(self):
        from apps.licensing.models import ProductLicenceOption

        for lt in LicenceType.objects.filter(is_active=True):
            ProductLicenceOption.objects.update_or_create(
                product=self.product, licence_type=lt,
                defaults={"is_enabled": self.cleaned_data.get(f"enabled_{lt.pk}", False), "price": self.cleaned_data.get(f"price_{lt.pk}"),
                          "monthly_quota": self.cleaned_data.get(f"quota_{lt.pk}"), "rate_limit_per_minute": self.cleaned_data.get(f"rate_{lt.pk}")},
            )

    def rows(self):
        """Group fields per licence type for the template."""
        from apps.licensing.models import LicenceType

        out = []
        for lt in LicenceType.objects.filter(is_active=True):
            out.append({"lt": lt, "enabled": self[f"enabled_{lt.pk}"], "price": self[f"price_{lt.pk}"],
                        "quota": self[f"quota_{lt.pk}"] if f"quota_{lt.pk}" in self.fields else None,
                        "rate": self[f"rate_{lt.pk}"] if f"rate_{lt.pk}" in self.fields else None})
        return out


class BundleForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Bundle
        fields = ["title", "description", "products", "licence_type", "discount_percent", "starts_at", "ends_at", "is_active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4}), "products": forms.CheckboxSelectMultiple,
                   "starts_at": forms.DateTimeInput(attrs={"type": "datetime-local"}), "ends_at": forms.DateTimeInput(attrs={"type": "datetime-local"})}

    def __init__(self, *args, vendor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["products"].queryset = Product.objects.filter(vendor=vendor, status="published", is_free=False, kind="download")
        self.fields["licence_type"].queryset = LicenceType.objects.filter(is_active=True)
        self.fields["licence_type"].required = False

    def clean(self):
        d = super().clean()
        if d.get("products") is not None and d["products"].count() < 2:
            self.add_error("products", "Choose at least two of your published, paid items.")
        if d.get("discount_percent") and not (5 <= d["discount_percent"] <= 80):
            self.add_error("discount_percent", "Bundle discounts must be between 5% and 80%.")
        return d


class VendorCouponForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Coupon
        fields = ["code", "description", "discount_type", "value", "max_discount", "min_purchase", "starts_at", "expires_at", "usage_limit", "per_user_limit", "products", "channel"]
        widgets = {"starts_at": forms.DateTimeInput(attrs={"type": "datetime-local"}), "expires_at": forms.DateTimeInput(attrs={"type": "datetime-local"})}

    def __init__(self, *args, vendor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["products"].queryset = Product.objects.filter(vendor=vendor)
        self.fields["products"].required = False
        self.fields["code"].required = False

    def clean(self):
        d = super().clean()
        if d.get("discount_type") == "percent" and d.get("value") and d["value"] > 90:
            self.add_error("value", "Maximum 90% discount.")
        return d
