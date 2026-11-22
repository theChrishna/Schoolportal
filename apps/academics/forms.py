from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.fields import DateDMYField

from . import services
from .models import AcademicYear, SchoolClass, Section


class ClassSectionField(forms.ChoiceField):
    """One drop-down list of classes and their sections. Cleans to (class, section or None)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("label", _("Class and section"))
        kwargs.setdefault("help_text", _("Classes and sections are set up on Data tools → Classes and sections."))
        super().__init__(choices=[], **kwargs)

    def refresh(self):
        self.choices = [("", _("Choose…"))] + services.class_choices()

    def clean(self, value):
        value = super().clean(value)
        if not value:
            return None
        try:
            return services.parse_class_choice(value)
        except (ValueError, SchoolClass.DoesNotExist, Section.DoesNotExist):
            raise forms.ValidationError(_("Please choose one of the options in the list."))


class ChangeClassForm(forms.Form):
    class_choice = ClassSectionField(label=_("New class and section"))
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000,
                             help_text=_("For example: section changed, or the class was entered wrongly."))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["class_choice"].refresh()


class YearForm(forms.ModelForm):
    start_date = DateDMYField(label=_("First day"))
    end_date = DateDMYField(label=_("Last day"))

    class Meta:
        model = AcademicYear
        fields = ["name", "start_date", "end_date"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not (len(name) == 7 and name[:4].isdigit() and name[4] == "-" and name[5:].isdigit()):
            raise forms.ValidationError(_("Write the year like this: 2026-27"))
        if AcademicYear.objects.filter(name=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("This year already exists."))
        return name

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and end <= start:
            self.add_error("end_date", _("The last day must be after the first day."))
        return cleaned

    def validate_unique(self):
        pass  # checked above, within the current institute


class ClassForm(forms.ModelForm):
    next_class = forms.ModelChoiceField(label=_("Moves up to"), queryset=SchoolClass.unscoped.none(), required=False,
                                        empty_label=_("None"))

    class Meta:
        model = SchoolClass
        fields = ["name", "position", "next_class", "is_last", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        others = SchoolClass.objects.exclude(pk=self.instance.pk) if self.instance.pk else SchoolClass.objects.all()
        self.fields["next_class"].queryset = others

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if SchoolClass.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Another class already has this name."))
        return name

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("is_last") and cleaned.get("next_class"):
            self.add_error("next_class", _("The last class of a course does not move up. Leave “Moves up to” empty."))
        return cleaned

    def validate_unique(self):
        pass


class SectionForm(forms.Form):
    name = forms.CharField(label=_("Name of the new section"), max_length=20, help_text=_("For example: A"))
