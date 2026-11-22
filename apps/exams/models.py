from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel


class Exam(TenantModel):
    """A main university exam that students of some classes must sit."""

    name = models.CharField(_("name of the exam"), max_length=200,
                            help_text=_("For example: BA Part I University Exam 2027"))
    academic_year = models.ForeignKey("academics.AcademicYear", verbose_name=_("academic year"),
                                      on_delete=models.PROTECT, related_name="exams")
    start_date = models.DateField(_("first day of the exam"))
    end_date = models.DateField(_("last day of the exam"), null=True, blank=True)
    classes = models.ManyToManyField("academics.SchoolClass", verbose_name=_("classes that sit this exam"),
                                     related_name="exams", blank=True)
    # Class names typed before classes existed; linked to classes on "Check class names".
    old_class_names = models.JSONField(default=list, blank=True, editable=False)
    notes = models.TextField(_("notes"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-start_date", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("exams:detail", args=[self.pk])

    @property
    def class_names(self):
        """Names of the classes that sit this exam (used by attendance and on screens)."""
        return [c.name for c in self.classes.all()]


class AttendanceSheet(TenantModel):
    """A scan or photo of a paper attendance sheet. Private storage, same checks as documents."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="sheets")
    title = models.CharField(_("name of the sheet"), max_length=100, blank=True,
                             help_text=_("For example: Hall 2, first day. Can be left empty."))
    storage_key = models.CharField(max_length=200, unique=True)  # random; never the original name
    original_name = models.CharField(max_length=150, blank=True)
    content_type = models.CharField(max_length=50)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["uploaded_at"]

    def __str__(self):
        return self.title or _("Sheet %(n)s") % {"n": self.pk}

    @property
    def extension(self):
        return self.storage_key.rsplit(".", 1)[-1]


class AttendanceEntry(TenantModel):
    """One entry of attendance from a sheet: who typed it, when, which classes and which sheet."""

    class Kind(models.TextChoices):
        FIRST = "first", _("First sheet: everyone marked")
        MORE_ABSENT = "more_absent", _("Another sheet: absent students added")

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.FIRST)
    class_names = models.JSONField(default=list)
    sheet = models.ForeignKey(AttendanceSheet, on_delete=models.PROTECT, null=True, blank=True, related_name="entries")
    sheet_name = models.CharField(max_length=100, blank=True)  # typed when no scan was uploaded
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)
    absent_count = models.PositiveIntegerField(default=0)
    appeared_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["entered_at"]


class Mark(models.TextChoices):
    APPEARED = "appeared", _("Took the exam")
    ABSENT = "absent", _("Absent from exam")


class ExamAttendance(TenantModel):
    """Whether one student took the exam. One row per student per exam."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="attendance")
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="exam_attendance")
    status = models.CharField(max_length=10, choices=Mark.choices)
    entry = models.ForeignKey(AttendanceEntry, on_delete=models.PROTECT, related_name="marks")

    class Meta:
        ordering = ["student__full_name"]
        constraints = [
            models.UniqueConstraint(fields=["exam", "student"], name="exams_one_mark_per_student"),
        ]


class AttendanceChange(TenantModel):
    """A correction of one mark, with the reason. Rows are only ever added."""

    attendance = models.ForeignKey(ExamAttendance, on_delete=models.PROTECT, related_name="changes")
    from_status = models.CharField(max_length=10, choices=Mark.choices)
    to_status = models.CharField(max_length=10, choices=Mark.choices)
    reason = models.TextField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at"]
