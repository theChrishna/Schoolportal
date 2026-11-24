import os

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.academics.forms import ClassSectionField
from apps.academics.models import Enrolment
from apps.core.fields import DateDMYField, PhoneInput

from .models import Guardian, Relation, Student
from .services import clean_text, normalize_phone
from .status import INITIAL_STATUSES, StudentStatus, allowed_next



def _phone(value, required=False):
    try:
        phone = normalize_phone(value)
    except ValueError as exc:
        raise forms.ValidationError(str(exc))
    if required and not phone:
        raise forms.ValidationError(_("Please fill this in."))
    return phone


class StudentForm(forms.ModelForm):
    """Edit a student's details. Status is changed separately (StatusChangeForm)."""

    class Meta:
        model = Student
        fields = [
            "admission_number", "full_name", "date_of_birth", "gender",
            "admission_date", "phone", "address",
        ]
        field_classes = {"date_of_birth": DateDMYField, "admission_date": DateDMYField}
        widgets = {"address": forms.Textarea(attrs={"rows": 2}), "phone": PhoneInput}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date_of_birth"].required = True
        self.fields["gender"].choices = [("", _("Choose…"))] + [c for c in self.fields["gender"].choices if c[0]]

    def clean_admission_number(self):
        number = clean_text(self.cleaned_data["admission_number"])
        clash = Student.objects.filter(admission_number=number).exclude(
            status=StudentStatus.ENTERED_IN_ERROR
        )
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError(_("This admission number is already used by another student. Check the number, or find that student with the search on the Students page."))
        return number

    def clean_full_name(self):
        return clean_text(self.cleaned_data["full_name"])

    def clean_phone(self):
        return _phone(self.cleaned_data["phone"])

    def validate_unique(self):
        # Uniqueness is checked in clean_admission_number (tenant-aware); skip Django's
        # model-level check, which does not know about the current institute.
        pass


class NewStudentForm(StudentForm):
    """Add a student (with their class for the current year), optionally with a first guardian."""

    admission_type = forms.ChoiceField(
        label=_("How is the student joining?"), widget=forms.RadioSelect, initial=Enrolment.How.ADMITTED, required=False,
        choices=[(Enrolment.How.ADMITTED, _("New admission")), (Enrolment.How.TRANSFERRED_IN, _("Transferred in mid-year"))],
        help_text=_("Students moving up from last year are not added here: they come through “Move students to the next year”."))
    class_choice = ClassSectionField()
    status = forms.ChoiceField(
        label=_("Study status"),
        choices=[(s.value, s.label) for s in INITIAL_STATUSES], initial=StudentStatus.ACTIVE
    )
    guardian_name = forms.CharField(label=_("Name of parent or guardian"), required=False, max_length=200)
    guardian_relation = forms.ChoiceField(
        label=_("Relation to the student"), choices=Relation.choices, initial=Relation.FATHER, required=False
    )
    guardian_phone = forms.CharField(label=_("Phone number of parent or guardian"), required=False, max_length=20,
                                     widget=PhoneInput)

    class Meta(StudentForm.Meta):
        fields = StudentForm.Meta.fields + ["status"]

    field_order = ["admission_number", "full_name", "date_of_birth", "gender", "phone", "address", "status",
                   "admission_type", "class_choice", "admission_date"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["class_choice"].refresh()
        from django.urls import reverse

        # The fee part below follows the class and the date of admission (a mid-year joiner is charged less): only
        # these and the fee part itself are sent (no personal details).
        live = {"hx-post": reverse("students:admission_fees"), "hx-trigger": "change", "hx-target": "#admission-fees",
                "hx-swap": "outerHTML",
                "hx-include": "[name='csrfmiddlewaretoken'], [name='class_choice'], [name='admission_date'], "
                              "#admission-fees input, #admission-fees select"}
        self.fields["class_choice"].widget.attrs.update(live)
        self.fields["admission_date"].widget.attrs.update(live)

    def clean_admission_type(self):
        return self.cleaned_data.get("admission_type") or Enrolment.How.ADMITTED

    def clean(self):
        cleaned = super().clean()
        name = clean_text(cleaned.get("guardian_name"))
        phone_raw = cleaned.get("guardian_phone")
        if name or phone_raw:
            if not name:
                self.add_error("guardian_name", _("Write the name of the parent or guardian, or leave both boxes empty."))
            try:
                cleaned["guardian_phone"] = _phone(phone_raw, required=True)
            except forms.ValidationError as exc:
                self.add_error("guardian_phone", exc)
        cleaned["guardian_name"] = name
        return cleaned

    def guardian_data(self):
        d = self.cleaned_data
        if not d.get("guardian_name"):
            return None
        return {"full_name": d["guardian_name"], "phone": d["guardian_phone"], "relation": d["guardian_relation"]}


class GuardianForm(forms.ModelForm):
    class Meta:
        model = Guardian
        fields = ["full_name", "phone", "alt_phone", "email", "address"]
        widgets = {"address": forms.Textarea(attrs={"rows": 2}), "phone": PhoneInput, "alt_phone": PhoneInput}

    def clean_full_name(self):
        return clean_text(self.cleaned_data["full_name"])

    def clean_phone(self):
        return _phone(self.cleaned_data["phone"], required=True)

    def clean_alt_phone(self):
        return _phone(self.cleaned_data["alt_phone"])

    def validate_unique(self):
        pass


class AddGuardianForm(GuardianForm):
    relation = forms.ChoiceField(label=_("Relation to the student"), choices=Relation.choices, initial=Relation.FATHER)
    is_primary_contact = forms.BooleanField(label=_("Main contact for this student"), required=False)

    class Meta(GuardianForm.Meta):
        fields = ["full_name", "relation", "phone", "alt_phone", "email", "address", "is_primary_contact"]


class StatusChangeForm(forms.Form):
    to_status = forms.ChoiceField(label=_("New study status"))
    effective_date = DateDMYField(label=_("From which date"), initial=timezone.localdate)
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 3}), max_length=1000,
                             help_text=_("For example: took transfer certificate, finished the course, or added twice by mistake."))

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        options = sorted(allowed_next(student.status), key=lambda s: list(StudentStatus).index(s))
        self.fields["to_status"].choices = [(s.value, s.label) for s in options]


class ImportUploadForm(forms.Form):
    MAX_BYTES = 5 * 1024 * 1024

    file = forms.FileField(label=_("File"), help_text=_("An Excel file (.xlsx) or a CSV file, up to 5 MB and 10,000 lines."))

    def clean_file(self):
        f = self.cleaned_data["file"]
        ext = os.path.splitext(f.name)[1].lower()
        if ext not in (".xlsx", ".csv"):
            raise forms.ValidationError(_("This kind of file can't be used. Choose an Excel file (.xlsx) or a CSV file. An older Excel file (.xls) must first be saved as .xlsx."))
        if f.size > self.MAX_BYTES:
            raise forms.ValidationError(_("The file is larger than 5 MB. Split it into smaller files."))
        return f
