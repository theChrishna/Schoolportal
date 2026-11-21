from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.roles import DOCUMENT_CATEGORIES

from .models import DocumentType
from .validation import FileRejected, read_upload

ACCEPT = ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"


class _FileField(forms.FileField):
    def __init__(self, **kwargs):
        kwargs.setdefault("label", _("File"))
        kwargs.setdefault("help_text", _("A PDF, JPG or PNG file, up to 10 MB."))
        super().__init__(widget=forms.ClearableFileInput(attrs={"accept": ACCEPT}), **kwargs)


class _CheckedFileMixin:
    def clean_file(self):
        try:
            return read_upload(self.cleaned_data["file"])
        except FileRejected as exc:
            raise forms.ValidationError(str(exc))


class UploadForm(_CheckedFileMixin, forms.Form):
    # Empty placeholder (no query); the real, institute-filtered list is set in __init__.
    document_type = forms.ModelChoiceField(queryset=DocumentType.unscoped.none(), label=_("Kind of document"), empty_label=_("Choose…"),
                                           error_messages={"invalid_choice": _("Choose a kind of document from the list.")})
    title = forms.CharField(label=_("Title"), required=False, max_length=150, help_text=_("Can be left empty. Useful when a student has more than one, for example: Term 1 receipt."))
    file = _FileField()

    def __init__(self, *args, types, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document_type"].queryset = types


class ReplaceForm(_CheckedFileMixin, forms.Form):
    file = _FileField(label=_("New copy"))


class RejectForm(forms.Form):
    reason = forms.CharField(
        label=_("What is wrong"), widget=forms.Textarea(attrs={"rows": 3}), max_length=1000,
        help_text=_("For example: the scan cannot be read, or it belongs to another student."),
    )


class DocumentTypeForm(forms.ModelForm):
    category = forms.ChoiceField(label=_("Used for"), choices=list(DOCUMENT_CATEGORIES.items()),
                                 help_text=_("This decides who can see these documents."))

    class Meta:
        model = DocumentType
        fields = ["name", "code", "category", "is_required", "allow_multiple", "guidance", "is_active", "sort_order"]

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if not code.replace("_", "").isalnum():
            raise forms.ValidationError(_("Use only letters, numbers and _ (the code is used in file names)."))
        clash = DocumentType.objects.filter(code=code)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError(_("Another kind of document already uses this short code. Choose a different one."))
        return code

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        clash = DocumentType.objects.filter(name__iexact=name)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError(_("Another kind of document already has this name. Choose a different name."))
        return name

    def validate_unique(self):
        pass  # checked above within the current institute


class BulkZipForm(forms.Form):
    file = forms.FileField(
        label=_("Zip file"),
        help_text=_("Up to 100 MB and 1,000 files. Each file up to 10 MB."),
        widget=forms.ClearableFileInput(attrs={"accept": ".zip,application/zip"}),
    )

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".zip"):
            raise forms.ValidationError(_("Choose a zip file (its name ends in .zip)."))
        return f
