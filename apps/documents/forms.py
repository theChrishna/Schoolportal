from django import forms

from apps.core.roles import DOCUMENT_CATEGORIES

from .models import DocumentType
from .validation import FileRejected, read_upload

ACCEPT = ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"


class _FileField(forms.FileField):
    def __init__(self, **kwargs):
        kwargs.setdefault("help_text", "PDF, JPG or PNG, up to 10 MB.")
        super().__init__(widget=forms.ClearableFileInput(attrs={"accept": ACCEPT}), **kwargs)


class _CheckedFileMixin:
    def clean_file(self):
        try:
            return read_upload(self.cleaned_data["file"])
        except FileRejected as exc:
            raise forms.ValidationError(str(exc))


class UploadForm(_CheckedFileMixin, forms.Form):
    # Empty placeholder (no query); the real, institute-filtered list is set in __init__.
    document_type = forms.ModelChoiceField(queryset=DocumentType.unscoped.none(), label="Document type")
    title = forms.CharField(required=False, max_length=150, help_text="Optional, for types that can have several files.")
    file = _FileField()

    def __init__(self, *args, types, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document_type"].queryset = types


class ReplaceForm(_CheckedFileMixin, forms.Form):
    file = _FileField(label="New file")


class RejectForm(forms.Form):
    reason = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}), max_length=1000,
        help_text="Tell the office what is wrong, e.g. 'unreadable scan' or 'uploaded to the wrong student'.",
    )


class DocumentTypeForm(forms.ModelForm):
    category = forms.ChoiceField(choices=list(DOCUMENT_CATEGORIES.items()))

    class Meta:
        model = DocumentType
        fields = ["name", "code", "category", "is_required", "allow_multiple", "guidance", "is_active", "sort_order"]

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if not code.replace("_", "").isalnum():
            raise forms.ValidationError("Use letters, digits and _ only (it is used in file names).")
        clash = DocumentType.objects.filter(code=code)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("Another document type already uses this code.")
        return code

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        clash = DocumentType.objects.filter(name__iexact=name)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("Another document type already has this name.")
        return name

    def validate_unique(self):
        pass  # checked above within the current institute


class BulkZipForm(forms.Form):
    file = forms.FileField(
        label="Zip file",
        help_text="Up to 100 MB and 1,000 files. Each file up to 10 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": ".zip,application/zip"}),
    )

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".zip"):
            raise forms.ValidationError("Upload a .zip file.")
        return f
