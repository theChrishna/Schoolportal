from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.fields import DateDMYField
from apps.documents.validation import FileRejected, read_upload
from apps.students.models import Student
from apps.students.status import StudentStatus

from .models import Exam, Mark


def class_choices():
    names = (Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR)
             .order_by("class_name").values_list("class_name", flat=True).distinct())
    return [(n, n) for n in names]


class ExamForm(forms.ModelForm):
    start_date = DateDMYField(label=_("First day of the exam"))
    end_date = DateDMYField(label=_("Last day of the exam"), required=False)
    class_names = forms.MultipleChoiceField(
        label=_("Classes that sit this exam"), widget=forms.CheckboxSelectMultiple,
        error_messages={"required": _("Tick at least one class.")},
    )

    class Meta:
        model = Exam
        fields = ["name", "academic_year", "start_date", "end_date", "class_names", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = class_choices()
        current = [(c, c) for c in (self.instance.class_names or []) if (c, c) not in choices]
        self.fields["class_names"].choices = choices + current

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", _("The last day cannot be before the first day."))
        return cleaned


class SheetUploadForm(forms.Form):
    title = forms.CharField(label=_("Name of the sheet"), max_length=100, required=False,
                            help_text=_("For example: Hall 2, first day. Can be left empty."))
    file = forms.FileField(label=_("Scan or photo of the attendance sheet"),
                           help_text=_("A PDF, JPG or PNG file, up to 10 MB."))

    def clean_file(self):
        try:
            return read_upload(self.cleaned_data["file"])
        except FileRejected as exc:
            raise forms.ValidationError(str(exc))


class AttendanceEntryForm(forms.Form):
    class_names = forms.MultipleChoiceField(
        label=_("Classes on this sheet"), widget=forms.CheckboxSelectMultiple,
        error_messages={"required": _("Tick the classes that are on this sheet.")},
    )
    sheet = forms.TypedChoiceField(label=_("Which uploaded sheet is this?"), required=False, coerce=int,
                                   empty_value=None)
    absent_numbers = forms.CharField(
        label=_("Admission numbers of the students marked ABSENT on the sheet"), required=False,
        widget=forms.Textarea(attrs={"rows": 5, "autocomplete": "off"}),
        help_text=_("Type only the absent students, one per line or separated by commas. "
                    "Leave empty if nobody was absent. Everyone else in these classes will be marked as having taken the exam."),
    )

    def __init__(self, *args, classes, sheets, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["class_names"].choices = [(c, c) for c in classes]
        self.fields["sheet"].choices = [("", _("No scan uploaded"))] + [(s.pk, str(s)) for s in sheets]


class CorrectMarkForm(forms.Form):
    to_status = forms.ChoiceField(label=_("The correct mark"), widget=forms.RadioSelect)
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 3}), max_length=1000)

    def __init__(self, *args, current, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["to_status"].choices = [(m.value, m.label) for m in Mark if m.value != current]


class MoreAbsentForm(forms.Form):
    class_names = forms.MultipleChoiceField(
        label=_("Classes on this sheet"), widget=forms.CheckboxSelectMultiple,
        error_messages={"required": _("Tick the classes that are on this sheet.")},
    )
    sheet = forms.TypedChoiceField(label=_("Which uploaded sheet is this?"), required=False, coerce=int, empty_value=None)
    sheet_name = forms.CharField(label=_("Name of this sheet"), max_length=100, required=False,
                                 help_text=_("Needed when no scan was uploaded. For example: Hall 2, day 3."))
    absent_numbers = forms.CharField(
        label=_("Admission numbers of the students marked ABSENT on this sheet"),
        widget=forms.Textarea(attrs={"rows": 5, "autocomplete": "off"}),
        help_text=_("One per line or separated by commas. Only these students change; nobody else does."),
    )

    def __init__(self, *args, classes, sheets, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["class_names"].choices = [(c, c) for c in classes]
        self.fields["sheet"].choices = [("", _("No scan uploaded"))] + [(s.pk, str(s)) for s in sheets]

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("sheet") and not (cleaned.get("sheet_name") or "").strip():
            self.add_error("sheet_name", _("Choose the uploaded sheet, or write a name for this sheet."))
        return cleaned
