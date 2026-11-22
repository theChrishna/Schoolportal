from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.fields import DateDMYField
from apps.students.models import Student
from apps.students.status import StudentStatus

from .models import Exam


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
