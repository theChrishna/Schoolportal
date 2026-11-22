from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel
from apps.core.tenancy import TenantManager

from .status import StudentStatus


class Gender(models.TextChoices):
    MALE = "male", _("Male")
    FEMALE = "female", _("Female")
    OTHER = "other", _("Other")


class Relation(models.TextChoices):
    FATHER = "father", _("Father")
    MOTHER = "mother", _("Mother")
    GUARDIAN = "guardian", _("Guardian")
    OTHER = "other", _("Other")


class Guardian(TenantModel):
    """A parent or guardian. Stored per institute; does not log in."""

    full_name = models.CharField(_("full name"), max_length=200)
    phone = models.CharField(_("phone number"), max_length=15, help_text=_("10-digit mobile number, for example 9876543210."))
    alt_phone = models.CharField(_("second phone number"), max_length=15, blank=True)
    email = models.EmailField(_("email address"), blank=True)
    address = models.TextField(_("address"), blank=True)

    class Meta:
        ordering = ["full_name"]
        indexes = [models.Index(fields=["institute", "phone"], name="students_guardian_phone")]

    def __str__(self):
        return self.full_name


class StudentQuerySet(models.QuerySet):
    def with_class(self, year=None):
        """Add the class and section of `year` (default: the current year) without one query per student."""
        from apps.academics.models import Enrolment
        from apps.academics.services import current_year

        year = year or current_year()
        enrolment = Enrolment.objects.filter(student=models.OuterRef("pk"), year=year, ended_at__isnull=True)
        return self.annotate(
            cur_class=models.Subquery(enrolment.values("school_class__name")[:1]),
            cur_section=models.Subquery(enrolment.values("section__name")[:1]),
            cur_position=models.Subquery(enrolment.values("school_class__position")[:1]),
        )

    def in_classes(self, classes, year=None, sections=None):
        """Students enrolled in `classes` (and `sections`, if given) in `year` (default: current year)."""
        from apps.academics.services import current_year

        year = year or current_year()
        filters = {"enrolments__year": year, "enrolments__ended_at__isnull": True,
                   "enrolments__school_class__in": classes}
        if sections:
            filters["enrolments__section__in"] = sections
        return self.filter(**filters).distinct()


StudentManager = TenantManager.from_queryset(StudentQuerySet)


class Student(TenantModel):
    admission_number = models.CharField(_("admission number"), max_length=50)
    full_name = models.CharField(_("full name"), max_length=200, help_text=_("As written in the official records."))
    date_of_birth = models.DateField(_("date of birth"), null=True, blank=True)
    gender = models.CharField(_("gender"), max_length=10, choices=Gender.choices, blank=True)
    # The class and section typed before classes existed. Kept only so the head can convert
    # them on "Check class names" (apps/academics/conversion.py). Screens never show or change them:
    # a student's class comes from their Enrolment for the current year.
    old_class_text = models.CharField(max_length=50, blank=True, editable=False)
    old_section_text = models.CharField(max_length=20, blank=True, editable=False)
    admission_date = models.DateField(_("date of admission"), null=True, blank=True)
    phone = models.CharField(_("phone number"), max_length=15, blank=True)
    address = models.TextField(_("address"), blank=True)
    status = models.CharField(max_length=20, choices=StudentStatus.choices, default=StudentStatus.ACTIVE)
    status_changed_at = models.DateTimeField(default=timezone.now)

    guardians = models.ManyToManyField(Guardian, through="StudentGuardian", related_name="students")

    class Meta:
        ordering = ["full_name"]
        constraints = [
            # Unique per institute, but a number used by an "entered in error" record can be reused.
            models.UniqueConstraint(
                fields=["institute", "admission_number"],
                condition=~Q(status=StudentStatus.ENTERED_IN_ERROR),
                name="students_admission_number_unique",
                violation_error_message=_("This admission number is already used by another student of this institute."),
            ),
        ]
        indexes = [
            models.Index(fields=["institute", "status"], name="students_status"),
        ]

    objects = StudentManager()

    def __str__(self):
        return f"{self.full_name} ({self.admission_number})"

    def get_absolute_url(self):
        return reverse("students:detail", args=[self.pk])

    # --- Class and section, from the enrolment in the current year ---------------------

    @cached_property
    def current_enrolment(self):
        from apps.academics.services import current_year

        year = current_year()
        if year is None:
            return None
        return self.enrolments.filter(year=year, ended_at__isnull=True).select_related("school_class", "section").first()

    @property
    def class_name(self):
        if "cur_class" in self.__dict__:  # annotated by StudentQuerySet.with_class()
            return self.cur_class or ""
        e = self.current_enrolment
        return e.school_class.name if e else ""

    @property
    def section(self):
        if "cur_section" in self.__dict__:
            return self.cur_section or ""
        e = self.current_enrolment
        return e.section.name if e and e.section_id else ""

    @property
    def class_section(self):
        if not self.class_name:
            return str(_("No class yet"))
        return f"{self.class_name} – {self.section}" if self.section else self.class_name


class StudentGuardian(TenantModel):
    """Link between a student and a guardian (many-to-many)."""

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="guardian_links")
    guardian = models.ForeignKey(Guardian, on_delete=models.PROTECT, related_name="student_links")
    relation = models.CharField(max_length=20, choices=Relation.choices, default=Relation.GUARDIAN)
    is_primary_contact = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary_contact", "guardian__full_name"]
        constraints = [
            models.UniqueConstraint(fields=["student", "guardian"], name="students_link_once"),
            models.UniqueConstraint(
                fields=["student"],
                condition=Q(is_primary_contact=True),
                name="students_one_primary_contact",
            ),
        ]

    def __str__(self):
        return f"{self.guardian} ({self.get_relation_display()}) of {self.student}"


class StudentStatusChange(TenantModel):
    """History of status changes. Rows are only ever added."""

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="status_changes")
    from_status = models.CharField(max_length=20, choices=StudentStatus.choices)
    to_status = models.CharField(max_length=20, choices=StudentStatus.choices)
    effective_date = models.DateField()
    reason = models.TextField()
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-changed_at", "-id"]


class StudentImport(TenantModel):
    """
    One uploaded import file, between preview and confirm.

    `rows` holds the checked rows (personal data) only while the preview is open.
    It is cleared on import, cancel, or after IMPORT_EXPIRY (see importer.clear_expired_imports).
    The record itself is kept with counts, as a record of who imported what.
    """

    class State(models.TextChoices):
        PREVIEW = "preview", _("Checked, not saved yet")
        IMPORTED = "imported", _("Saved")
        CANCELLED = "cancelled", _("Cancelled")
        EXPIRED = "expired", _("Too old, not saved")

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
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

    def __str__(self):
        return f"{self.file_name} ({self.get_state_display()})"
