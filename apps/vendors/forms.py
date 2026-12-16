from django import forms

from apps.accounts.forms import StyledFormMixin

from .models import VendorDocument, VendorProfile


class VendorApplicationForm(StyledFormMixin, forms.ModelForm):
    accept_agreement = forms.BooleanField(label="I accept the Codexa Vendor Agreement and Content Policy")

    class Meta:
        model = VendorProfile
        fields = [
            "vendor_type", "store_name", "legal_name", "registration_number", "tax_id", "tagline", "description",
            "contact_email", "contact_phone", "website", "country", "city", "address", "is_exclusive",
        ]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}
        labels = {"is_exclusive": "I will sell my items exclusively on Codexa (earns an Exclusive author badge)"}


class VendorDocumentForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = VendorDocument
        fields = ["kind", "file"]

    def clean_file(self):
        f = self.cleaned_data["file"]
        ext = f.name.rsplit(".", 1)[-1].lower()
        if ext not in {"pdf", "jpg", "jpeg", "png"}:
            raise forms.ValidationError("Upload a PDF, JPG or PNG file.")
        if f.size > 10 * 1024 * 1024:
            raise forms.ValidationError("Maximum size is 10 MB.")
        return f


class StorefrontForm(StyledFormMixin, forms.ModelForm):
    SECTION_CHOICES = [("featured", "Featured items"), ("bundles", "Bundles"), ("items", "All items"), ("reviews", "Recent reviews"), ("about", "About")]
    section_1 = forms.ChoiceField(choices=SECTION_CHOICES, label="Section 1")
    section_2 = forms.ChoiceField(choices=SECTION_CHOICES, label="Section 2")
    section_3 = forms.ChoiceField(choices=SECTION_CHOICES, label="Section 3")
    section_4 = forms.ChoiceField(choices=SECTION_CHOICES, label="Section 4")
    section_5 = forms.ChoiceField(choices=SECTION_CHOICES, label="Section 5")
    sw_tagline = forms.CharField(required=False, max_length=140, label="Tagline (Kiswahili)")
    sw_description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), label="About (Kiswahili)")
    fr_tagline = forms.CharField(required=False, max_length=140, label="Tagline (Français)")
    fr_description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), label="About (Français)")

    class Meta:
        model = VendorProfile
        fields = ["store_name", "tagline", "description", "logo", "cover_image", "contact_email", "contact_phone", "website", "city",
                  "brand_color", "accent_color", "layout", "hero_heading", "hero_subheading", "announcement", "featured_products"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5}), "brand_color": forms.TextInput(attrs={"type": "color"}),
                   "accent_color": forms.TextInput(attrs={"type": "color"}), "featured_products": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.catalog.models import Product

        self.fields["featured_products"].queryset = Product.objects.filter(vendor=self.instance, status="published")
        self.fields["featured_products"].required = False
        for i, s in enumerate(self.instance.sections(), 1):
            self.fields[f"section_{i}"].initial = s
        tr = self.instance.translations or {}
        for lang in ("sw", "fr"):
            self.fields[f"{lang}_tagline"].initial = (tr.get(lang) or {}).get("tagline", "")
            self.fields[f"{lang}_description"].initial = (tr.get(lang) or {}).get("description", "")

    def clean_featured_products(self):
        fp = self.cleaned_data.get("featured_products")
        if fp is not None and fp.count() > 6:
            raise forms.ValidationError("Pin at most 6 items.")
        return fp

    def clean(self):
        d = super().clean()
        order = [d.get(f"section_{i}") for i in range(1, 6)]
        if len(set(order)) != 5:
            raise forms.ValidationError("Each section can appear only once in the layout order.")
        return d

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.section_order = [self.cleaned_data[f"section_{i}"] for i in range(1, 6)]
        tr = dict(obj.translations or {})
        for lang in ("sw", "fr"):
            vals = {k: self.cleaned_data[f"{lang}_{k}"].strip() for k in ("tagline", "description") if self.cleaned_data.get(f"{lang}_{k}", "").strip()}
            if vals:
                tr[lang] = vals
            else:
                tr.pop(lang, None)
        obj.translations = tr
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class PayoutSettingsForm(StyledFormMixin, forms.ModelForm):
    """Vendors choose among the payout methods the marketplace has enabled (Admin → Finance → Payout methods)."""

    payout_method = forms.ChoiceField(label="Payout method", widget=forms.RadioSelect)
    payout_currency = forms.ChoiceField(label="Receive payouts in")

    class Meta:
        model = VendorProfile
        fields = ["payout_method", "payout_currency", "payout_schedule", "auto_payout_minimum"]
        labels = {"payout_schedule": "Payout schedule", "auto_payout_minimum": "Only pay out automatically when my balance is at least (USD)"}
        widgets = {"payout_schedule": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        from apps.finance.models import PAYOUT_FIELDS, REQUIRED_PAYOUT_FIELDS, PayoutMethod

        super().__init__(*args, **kwargs)
        self.methods = list(PayoutMethod.enabled().order_by("order", "name"))
        self.fields["payout_method"].choices = [(m.code, m.name) for m in self.methods]
        currencies = sorted({c for m in self.methods for c in m.currency_list()})
        self.fields["payout_currency"].choices = [(c, c) for c in currencies]
        if self.instance.payout_method not in {m.code for m in self.methods}:
            self.initial["payout_method"] = self.methods[0].code if self.methods else ""
        self.fields["auto_payout_minimum"].required = False
        dest = self.instance.payout_destination()
        self.detail_keys = {}
        for m in self.methods:
            required = REQUIRED_PAYOUT_FIELDS.get(m.code) or {f[0] for f in PAYOUT_FIELDS.get(m.code, [])}
            for key, label, kind, help_text in PAYOUT_FIELDS.get(m.code, []):
                cls = forms.EmailField if kind == "email" else forms.CharField
                attrs = {"type": kind, "data-method": m.code, "autocomplete": "off"}
                self.fields[key] = cls(required=False, label=label + ("" if key in required else " (optional)"), help_text=help_text,
                                       initial=dest.get(key, ""), max_length=120, widget=forms.TextInput(attrs=attrs) if kind != "email" else forms.EmailInput(attrs=attrs))
                self.fields[key].widget.attrs.setdefault("class", "input")
                self.detail_keys.setdefault(m.code, []).append(key)
        self.required_keys = {m.code: REQUIRED_PAYOUT_FIELDS.get(m.code) or set(self.detail_keys.get(m.code, [])) for m in self.methods}

    def method_groups(self):
        """[(PayoutMethod, [bound fields])] for the template."""
        return [(m, [self[k] for k in self.detail_keys.get(m.code, [])]) for m in self.methods]

    def clean(self):
        import re

        data = super().clean()
        code = data.get("payout_method")
        method = next((m for m in self.methods if m.code == code), None)
        if not method:
            raise forms.ValidationError("Choose one of the available payout methods.")
        for key in self.required_keys.get(code, ()):
            if not (data.get(key) or "").strip():
                self.add_error(key, "Required for this payout method.")
        for key in ("mpesa_phone", "airtel_phone"):
            if code in ("mpesa", "airtel_money") and data.get(key) and not re.fullmatch(r"\+?\d{9,13}", re.sub(r"[\s-]", "", data[key])):
                self.add_error(key, "Enter a valid phone number, e.g. 0712 345 678 or +254712345678.")
        if code == "stripe" and data.get("stripe_account") and not data["stripe_account"].startswith("acct_"):
            self.add_error("stripe_account", "Stripe account IDs start with acct_.")
        cur = data.get("payout_currency")
        if cur and cur not in method.currency_list():
            self.add_error("payout_currency", f"{method.name} pays out in {', '.join(method.currency_list())}.")
        floor = method.minimum()
        if data.get("auto_payout_minimum") is not None and data["auto_payout_minimum"] < floor:
            self.add_error("auto_payout_minimum", f"Must be at least the {method.name} minimum of ${floor}.")
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        details = dict(obj.payout_details or {})
        for keys in self.detail_keys.values():
            for k in keys:
                v = (self.cleaned_data.get(k) or "").strip()
                if v:
                    details[k] = v
                elif k in self.detail_keys.get(obj.payout_method, []):
                    details.pop(k, None)  # cleared field of the selected method
        obj.mpesa_phone = details.pop("mpesa_phone", obj.mpesa_phone if obj.payout_method != "mpesa" else "")
        obj.payout_details = details
        if commit:
            obj.save()
        return obj