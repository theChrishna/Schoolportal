from decimal import Decimal

from django import forms
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.fields import DateDMYField
from apps.academics.models import AcademicYear
from apps.documents.models import StudentDocument
from apps.documents.validation import FileRejected, read_upload
from apps.exams.models import Exam
from apps.students.models import Student
from apps.students.services import clean_text
from apps.students.status import StudentStatus

from .models import Payment, Scheme


def money_field(label, required=True, help_text=""):
    return forms.DecimalField(
        label=label, required=required, max_digits=12, decimal_places=2, min_value=Decimal("0.01"),
        help_text=help_text or _("In rupees, for example 12000 or 12000.50."),
        widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"}),
        error_messages={
            "invalid": _("Write the amount in rupees with numbers only, for example 12000 or 12000.50."),
            "min_value": _("The amount must be more than zero."),
            "max_decimal_places": _("Use at most 2 digits after the point (paise)."),
        },
    )


class SchemeForm(forms.ModelForm):
    class Meta:
        model = Scheme
        fields = ["name", "code", "funder", "rules", "requires_exam", "allow_excused",
                  "undertaking_blocks_approval", "is_active"]
        widgets = {"rules": forms.Textarea(attrs={"rows": 4})}

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if not code.replace("_", "").isalnum():
            raise forms.ValidationError(_("Use only letters, numbers and _ (the code is used in files)."))
        clash = Scheme.objects.filter(code=code).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError(_("Another scheme already uses this short code. Choose a different one."))
        return code

    def validate_unique(self):
        pass  # checked above, within the current institute


class ApplicationForm(forms.Form):
    admission_number = forms.CharField(label=_("Admission number of the student"), max_length=50)
    scheme = forms.ModelChoiceField(label=_("Scholarship scheme"), queryset=Scheme.unscoped.none(),
                                    empty_label=_("Choose…"))
    academic_year = forms.ModelChoiceField(label=_("Academic year"), queryset=AcademicYear.unscoped.none(),
                                           empty_label=_("Choose…"))
    applied_on = DateDMYField(label=_("Date of application"), required=False)
    amount_sanctioned = money_field(_("Amount sanctioned"), required=False,
                                    help_text=_("Can be filled in later, when the scholarship is approved."))
    sanction_reference = forms.CharField(label=_("Sanction letter number"), max_length=100, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scheme"].queryset = Scheme.objects.filter(is_active=True)
        self.fields["academic_year"].queryset = AcademicYear.objects.filter(is_closed=False)
        # Student picker: matching students are suggested below the box (static/js/live.js). Choosing one only
        # fills in the number; the person still presses "Save the application".
        number = self.fields["admission_number"]
        number.help_text = _("Type the admission number, or part of the name, then choose the student from the list "
                             "below the box (click, or use the arrow keys and press Enter).")
        number.widget.attrs.update({"data-suggest": reverse("scholarships:create"), "data-suggest-pick": "fill",
                                    "autocomplete": "off"})

    def clean_admission_number(self):
        number = clean_text(self.cleaned_data["admission_number"])
        student = Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR).filter(admission_number=number).first()
        if student is None:
            raise forms.ValidationError(_("No student has this admission number. Check the number on the student's record."))
        self.student = student
        return number


class ReasonForm(forms.Form):
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 3}), max_length=1000)

    def __init__(self, *args, required=True, help_text="", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"].required = required
        if help_text:
            self.fields["reason"].help_text = help_text


class ApproveForm(ReasonForm):
    amount_sanctioned = money_field(_("Amount sanctioned"), required=False)
    sanction_reference = forms.CharField(label=_("Sanction letter number"), max_length=100, required=False)


class PaymentForm(forms.Form):
    amount = money_field(_("Amount paid"))
    paid_on = DateDMYField(label=_("Date of payment"))
    reference = forms.CharField(label=_("Reference number"), max_length=100, required=False,
                                help_text=_("For example the transaction or sanction number."))
    route = forms.ChoiceField(label=_("How the money went"), choices=Payment.Route.choices,
                              initial=Payment.Route.UNKNOWN)


class UndertakingUploadForm(forms.Form):
    file = forms.FileField(label=_("Scan or photo of the signed undertaking"),
                           help_text=_("A PDF, JPG or PNG file, up to 10 MB."))

    def clean_file(self):
        try:
            return read_upload(self.cleaned_data["file"])
        except FileRejected as exc:
            raise forms.ValidationError(str(exc))


class UndertakingChooseForm(forms.Form):
    document = forms.ModelChoiceField(label=_("A signed undertaking already on the Documents tab"),
                                      queryset=StudentDocument.unscoped.none(), empty_label=_("Choose…"))

    def __init__(self, *args, documents, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document"].queryset = documents


class DueForm(forms.Form):
    amount = money_field(_("Amount to pay back"))
    reason = forms.CharField(label=_("Why the amount is different"), required=False,
                             widget=forms.Textarea(attrs={"rows": 2}), max_length=1000,
                             help_text=_("Only needed if the amount is not the money paid."))


class RepaymentForm(forms.Form):
    amount = money_field(_("Amount paid back"))
    paid_on = DateDMYField(label=_("Date paid back"))
    reference = forms.CharField(label=_("Receipt or reference number"), max_length=100, required=False)
    proof_document = forms.ModelChoiceField(label=_("Proof document"), required=False,
                                            queryset=StudentDocument.unscoped.none(), empty_label=_("No proof document"))

    def __init__(self, *args, proofs, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["proof_document"].queryset = proofs

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("reference", "").strip() and not cleaned.get("proof_document"):
            raise forms.ValidationError(_("Write the receipt or reference number, or choose a proof document."))
        return cleaned


class ExamByHandForm(forms.Form):
    exam = forms.ModelChoiceField(label=_("Exam"), queryset=Exam.unscoped.none(), empty_label=_("Choose…"))
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 3}), max_length=1000,
                             help_text=_("For example: the payment came after the exam, but the scheme's rule still applies."))

    def __init__(self, *args, exams, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["exam"].queryset = exams
