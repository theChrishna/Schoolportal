"""
Staff records, departments and designations, and the institute's calendar (holidays, working days).

- One StaffMember per institute: a person working at two institutes has two records.
- Personal details are kept to what is needed: no Aadhaar number, no bank details, no PAN.
  Salary, PF, ESI and tax will live in separate payroll tables that point at StaffMember.
- StaffChange rows (joined, left, job changes) are only ever added.
- The login link is optional: most staff never log in.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel
from apps.students.models import Gender


class Department(TenantModel):
    name = models.CharField(_("name of the department"), max_length=100, help_text=_("For example: Commerce, Office, Library"))
    is_active = models.BooleanField(_("in use"), default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["institute", "name"], name="staff_department_name_unique")]

    def __str__(self):
        return self.name


class Designation(TenantModel):
    name = models.CharField(_("name of the designation"), max_length=100, help_text=_("For example: Assistant Professor, Clerk"))
    is_active = models.BooleanField(_("in use"), default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["institute", "name"], name="staff_designation_name_unique")]

    def __str__(self):
        return self.name


class JobKind(models.TextChoices):
    PERMANENT = "permanent", _("Permanent")
    PROBATION = "probation", _("On probation")
    CONTRACT = "contract", _("Contract")
    PART_TIME = "part_time", _("Part-time")
    VISITING = "visiting", _("Visiting")


class StaffStatus(models.TextChoices):
    WORKING = "working", _("Working")
    LEFT = "left", _("Left the institute")


class StaffMember(TenantModel):
    staff_number = models.CharField(_("staff number"), max_length=30, help_text=_("The institute's own number for this person."))
    full_name = models.CharField(_("full name"), max_length=200)
    gender = models.CharField(_("gender"), max_length=10, choices=Gender.choices, blank=True)
    date_of_birth = models.DateField(_("date of birth"), null=True, blank=True)
    phone = models.CharField(_("phone number"), max_length=15, blank=True)
    email = models.EmailField(_("email"), blank=True)
    address = models.TextField(_("address"), blank=True)
    emergency_name = models.CharField(_("emergency contact: name"), max_length=200, blank=True)
    emergency_phone = models.CharField(_("emergency contact: phone number"), max_length=15, blank=True)
    department = models.ForeignKey(Department, verbose_name=_("department"), on_delete=models.PROTECT, null=True,
                                   blank=True, related_name="staff")
    designation = models.ForeignKey(Designation, verbose_name=_("designation"), on_delete=models.PROTECT, null=True,
                                    blank=True, related_name="staff")
    job_kind = models.CharField(_("kind of job"), max_length=12, choices=JobKind.choices, default=JobKind.PERMANENT)
    joining_date = models.DateField(_("joining date"))
    status = models.CharField(max_length=10, choices=StaffStatus.choices, default=StaffStatus.WORKING)
    left_on = models.DateField(_("date left"), null=True, blank=True)
    left_reason = models.TextField(_("why they left"), blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=_("portal login"), on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="staff_records")

    class Meta:
        ordering = ["full_name"]
        indexes = [models.Index(fields=["institute", "status"], name="staff_status")]
        constraints = [
            models.UniqueConstraint(fields=["institute", "staff_number"], name="staff_number_unique"),
            # One staff record per login in an institute.
            models.UniqueConstraint(fields=["institute", "user"], condition=Q(user__isnull=False), name="staff_one_per_login"),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.staff_number})"

    def get_absolute_url(self):
        return reverse("staff:detail", args=[self.pk])

    @property
    def is_working(self):
        return self.status == StaffStatus.WORKING


class StaffChange(TenantModel):
    """History: joined, left, joined again, job changes. Rows are only ever added."""

    class Kind(models.TextChoices):
        JOINED = "joined", _("Joined")
        LEFT = "left", _("Left the institute")
        REJOINED = "rejoined", _("Joined again")
        JOB = "job", _("Job changed")

    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="changes")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    effective_date = models.DateField()
    details = models.JSONField(default=dict, blank=True)  # {"department": ["Office", "Library"], ...}
    reason = models.TextField(blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-effective_date", "-changed_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Staff history is never changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Staff history is never deleted.")


class Holiday(TenantModel):
    day = models.DateField(_("date"))
    name = models.CharField(_("name of the holiday"), max_length=100, help_text=_("For example: Diwali"))

    class Meta:
        ordering = ["day"]
        constraints = [models.UniqueConstraint(fields=["institute", "day"], name="staff_holiday_one_per_day")]

    def __str__(self):
        return f"{self.day:%d-%m-%Y} {self.name}"


class WorkingWeek(TenantModel):
    """Which weekdays are working days, from a date onwards. A new rule never rewrites earlier days."""

    class Saturdays(models.TextChoices):
        ALL = "all", _("Every Saturday is a working day")
        SECOND_FOURTH_OFF = "2_4_off", _("2nd and 4th Saturday off")
        NONE = "none", _("Saturday is a day off")

    effective_from = models.DateField(_("from"))
    weekdays = models.JSONField(_("working days"), default=list)  # 0 = Monday ... 4 = Friday, 6 = Sunday
    saturdays = models.CharField(_("Saturdays"), max_length=8, choices=Saturdays.choices, default=Saturdays.ALL)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-effective_from"]
        constraints = [models.UniqueConstraint(fields=["institute", "effective_from"], name="staff_working_week_one_per_day")]


class StaffImport(TenantModel):
    """One uploaded staff file between check and save. Rows (personal data) are cleared afterwards."""

    class State(models.TextChoices):
        PREVIEW = "preview", _("Checked, not saved yet")
        IMPORTED = "imported", _("Saved")
        CANCELLED = "cancelled", _("Cancelled")
        EXPIRED = "expired", _("Too old, not saved")

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    file_name = models.CharField(max_length=255)
    state = models.CharField(max_length=20, choices=State.choices, default=State.PREVIEW)
    headers = models.JSONField(default=list, blank=True)
    rows = models.JSONField(default=list, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    warning_count = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class AttendanceStatus(models.TextChoices):
    PRESENT = "present", _("Present")
    ABSENT = "absent", _("Absent")
    HALF_DAY = "half_day", _("Half day")
    LATE = "late", _("Late")
    ON_LEAVE = "on_leave", _("On leave")


class StaffAttendance(TenantModel):
    """One mark per staff member per day. A change on an earlier day is kept in AttendanceChange."""

    class Source(models.TextChoices):
        BY_HAND = "by_hand", _("Marked by hand")
        LEAVE = "leave", _("From an approved leave")
        DEVICE = "device", _("From the attendance machine")
        FILE = "file", _("From a file")

    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="attendance")
    day = models.DateField()
    status = models.CharField(max_length=10, choices=AttendanceStatus.choices)
    note = models.CharField(_("note"), max_length=200, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.BY_HAND)
    in_time = models.TimeField(null=True, blank=True)  # for an attendance machine later
    out_time = models.TimeField(null=True, blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    marked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["day"]
        indexes = [models.Index(fields=["institute", "day"], name="staff_attendance_day")]
        constraints = [models.UniqueConstraint(fields=["staff", "day"], name="staff_attendance_one_per_day")]


class AttendanceChange(TenantModel):
    """A mark changed after its day: what it was, what it became, why. Only ever added."""

    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="attendance_changes")
    day = models.DateField()
    from_status = models.CharField(max_length=10, choices=AttendanceStatus.choices)
    to_status = models.CharField(max_length=10, choices=AttendanceStatus.choices)
    reason = models.TextField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-changed_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Attendance changes are never changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Attendance changes are never deleted.")
