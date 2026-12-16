from django import forms

from .models import NotificationPreference, User

INPUT = "w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm focus:border-brand focus:ring-2 focus:ring-brand/30 outline-none"


class StyledFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            if isinstance(f.widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.RadioSelect)):
                f.widget.attrs.setdefault("class", "h-4 w-4 rounded accent-brand")
            else:
                f.widget.attrs.setdefault("class", INPUT)


class ProfileForm(StyledFormMixin, forms.ModelForm):
    github = forms.URLField(required=False)
    x = forms.URLField(required=False, label="X / Twitter")
    linkedin = forms.URLField(required=False)

    class Meta:
        model = User
        fields = ["display_name", "first_name", "last_name", "avatar", "bio", "website", "country", "city", "preferred_currency", "marketing_consent"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key in ("github", "x", "linkedin"):
            self.fields[key].initial = (self.instance.social_links or {}).get(key, "")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.social_links = {k: self.cleaned_data[k] for k in ("github", "x", "linkedin") if self.cleaned_data.get(k)}
        if commit:
            user.save()
        return user


class NotificationPreferenceForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = NotificationPreference
        exclude = ["user", "created_at", "updated_at"]


class PhoneForm(StyledFormMixin, forms.Form):
    phone = forms.RegexField(regex=r"^\+?[1-9]\d{7,14}$", help_text="International format, e.g. +254712345678")

    def clean_phone(self):
        p = self.cleaned_data["phone"]
        if not p.startswith("+"):
            p = "+" + p
        return p


class PhoneCodeForm(StyledFormMixin, forms.Form):
    code = forms.RegexField(regex=r"^\d{6}$", max_length=6)


class DeactivateForm(StyledFormMixin, forms.Form):
    ACTION = [("deactivate", "Deactivate my account (I can come back later)"), ("delete", "Permanently delete my personal data")]
    action = forms.ChoiceField(choices=ACTION, widget=forms.RadioSelect)
    confirm = forms.CharField(help_text='Type "CONFIRM" to proceed')

    def clean_confirm(self):
        if self.cleaned_data["confirm"] != "CONFIRM":
            raise forms.ValidationError('Please type "CONFIRM".')
        return self.cleaned_data["confirm"]
