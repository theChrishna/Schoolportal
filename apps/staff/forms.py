import datetime
import os

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core import access
from apps.core.fields import DateDMYField, PhoneInput
from apps.students.services import clean_text, normalize_phone

from .calendar import WEEKDAY_NAMES
from .models import Department, Designation, Holiday, JobKind, Leave, LeaveType, StaffMember, StaffStatus, WorkingWeek


def _phone(value):
    try:
        return normalize_phone(value)
    except ValueError as exc:
        raise forms.ValidationError(str(exc))


class StaffForm(forms.ModelForm):
    date_of_birth = DateDMYField(label=_("Date of birth"), required=False)
    joining_date = DateDMYField(label=_("Joining date"))
    department = forms.ModelChoiceField(label=_("Department"), queryset=Department.unscoped.none(), required=False,
                                        empty_label=_("Choose…"))
    designation = forms.ModelChoiceField(label=_("Designation"), queryset=Designation.unscoped.none(), required=False,
                                         empty_label=_("Choose…"))
    login_email = forms.EmailField(label=_("Portal login (email)"), required=False,
                                   help_text=_("Only if this person also uses the portal. Leave empty for most staff."))

    class Meta:
        model = StaffMember
        fields = ["staff_number", "full_name", "department", "designation", "job_kind", "joining_date", "gender",
                  "date_of_birth", "phone", "email", "address", "emergency_name", "emergency_phone"]
        widgets = {"address": forms.Textarea(attrs={"rows": 2}), "phone": PhoneInput, "emergency_phone": PhoneInput}

    def __init__(self, *args, institute=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.institute = institute
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["designation"].queryset = Designation.objects.filter(is_active=True)
        if self.instance.pk:
            # Joining date changes go through "Joined again"; job changes through "Change job".
            for name in ("department", "designation", "job_kind", "joining_date"):
                del self.fields[name]
            if self.instance.user_id:
                self.fields["login_email"].initial = self.instance.user.email

    def clean_staff_number(self):
        number = clean_text(self.cleaned_data["staff_number"])
        if StaffMember.objects.filter(staff_number__iexact=number).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Another staff member of this institute already has this staff number."))
        return number

    def clean_full_name(self):
        return clean_text(self.cleaned_data["full_name"])

    def clean_phone(self):
        return _phone(self.cleaned_data.get("phone"))

    def clean_emergency_phone(self):
        return _phone(self.cleaned_data.get("emergency_phone"))

    def clean_joining_date(self):
        day = self.cleaned_data["joining_date"]
        if day and day > timezone.localdate() + datetime.timedelta(days=90):
            raise forms.ValidationError(_("The joining date is too far in the future."))
        return day

    def clean_login_email(self):
        email = (self.cleaned_data.get("login_email") or "").strip().lower()
        if not email:
            return None
        user = get_user_model().objects.filter(email__iexact=email).first()
        if user is None or self.institute not in access.user_institutes(user):
            raise forms.ValidationError(_("No portal user with this email works at this institute. "
                                          "The system administrator gives portal access first."))
        if StaffMember.objects.filter(user=user).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("This login is already linked to another staff record of this institute."))
        return user

    def validate_unique(self):
        pass  # checked above, within the current institute


class JobForm(forms.Form):
    department = forms.ModelChoiceField(label=_("Department"), queryset=Department.unscoped.none(), required=False,
                                        empty_label=_("None"))
    designation = forms.ModelChoiceField(label=_("Designation"), queryset=Designation.unscoped.none(), required=False,
                                         empty_label=_("None"))
    job_kind = forms.ChoiceField(label=_("Kind of job"), choices=JobKind.choices)
    effective_date = DateDMYField(label=_("From"))
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["designation"].queryset = Designation.objects.filter(is_active=True)


class DateReasonForm(forms.Form):
    day = DateDMYField(label=_("Date"))
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)


class NameForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=100)


class HolidayForm(forms.Form):
    day = DateDMYField(label=_("Date"))
    name = forms.CharField(label=_("Name of the holiday"), max_length=100, help_text=_("For example: Diwali"))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("day") and Holiday.objects.filter(day=cleaned["day"]).exists():
            self.add_error("day", _("There is already a holiday on this date."))
        return cleaned


class WorkingWeekForm(forms.Form):
    weekdays = forms.MultipleChoiceField(
        label=_("Working days"), widget=forms.CheckboxSelectMultiple,
        choices=[(str(i), WEEKDAY_NAMES[i]) for i in (0, 1, 2, 3, 4, 6)],
        help_text=_("Saturday is chosen below."), required=False)
    saturdays = forms.ChoiceField(label=_("Saturdays"), choices=WorkingWeek.Saturdays.choices, widget=forms.RadioSelect)
    effective_from = DateDMYField(label=_("From"), help_text=_("Days before this date keep the old rule."))

    def clean_effective_from(self):
        day = self.cleaned_data["effective_from"]
        if WorkingWeek.objects.filter(effective_from=day).exists():
            raise forms.ValidationError(_("There is already a rule starting on this date."))
        return day

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("weekdays") and cleaned.get("saturdays") == WorkingWeek.Saturdays.NONE:
            raise forms.ValidationError(_("Choose at least one working day."))
        return cleaned


class StaffImportForm(forms.Form):
    MAX_BYTES = 5 * 1024 * 1024

    file = forms.FileField(label=_("File"), help_text=_("An Excel file (.xlsx) or a CSV file, up to 5 MB."))

    def clean_file(self):
        f = self.cleaned_data["file"]
        if os.path.splitext(f.name)[1].lower() not in (".xlsx", ".csv"):
            raise forms.ValidationError(_("Choose an Excel file (.xlsx) or a CSV file."))
        if f.size > self.MAX_BYTES:
            raise forms.ValidationError(_("The file is bigger than 5 MB. Split it into smaller files."))
        return f


# --- Leave ---------------------------------------------------------------------------------------------------------


class StaffChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.full_name} ({obj.staff_number})"


class LeaveForm(forms.Form):
    staff = StaffChoiceField(label=_("Staff member"), queryset=StaffMember.unscoped.none(), empty_label=_("Choose…"))
    leave_type = forms.ModelChoiceField(label=_("Kind of leave"), queryset=LeaveType.unscoped.none(), empty_label=_("Choose…"))
    start = DateDMYField(label=_("First day of leave"))
    end = DateDMYField(label=_("Last day of leave"), required=False,
                       help_text=_("Leave empty for a leave of one day. Type the digits, for example 05082007."))
    half = forms.ChoiceField(label=_("Whole days or half a day"), choices=Leave.Half.choices, required=False)
    reason = forms.CharField(label=_("Reason"), max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["staff"].queryset = StaffMember.objects.filter(status=StaffStatus.WORKING).order_by("full_name")
        self.fields["leave_type"].queryset = LeaveType.objects.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("start") and not cleaned.get("end"):
            cleaned["end"] = cleaned["start"]
        return cleaned


class LeaveTypeForm(forms.ModelForm):
    class Meta:
        model = LeaveType
        fields = ["code", "name", "days_per_year", "carry_forward_max", "max_per_leave", "half_days", "permanent_only", "paid",
                  "certificate_after", "is_active"]

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if LeaveType.objects.filter(code__iexact=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Another kind of leave already has this code."))
        return code

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("days_per_year") is None and cleaned.get("carry_forward_max") is not None:
            self.add_error("carry_forward_max", _("Leave with no limit is not carried forward. Leave this empty."))
        if cleaned.get("days_per_year") is not None and cleaned.get("max_per_leave") is not None:
            self.add_error("max_per_leave", _("Use either days a year or most days for one leave, not both."))
        for name in ("days_per_year", "carry_forward_max", "max_per_leave"):
            if cleaned.get(name) is not None and (cleaned[name] < 0 or cleaned[name] * 2 != int(cleaned[name] * 2)):
                self.add_error(name, _("Write whole or half days, for example 12 or 7.5."))
        return cleaned

    def validate_unique(self):
        pass  # checked above, within the current institute


class LeaveYearForm(forms.Form):
    start = DateDMYField(label=_("First day of the leave year"),
                         help_text=_("Usually 01-01 (January to December). Type the digits, for example 01012026."))


class ReasonForm(forms.Form):
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=300)
