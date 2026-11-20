from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.core.models import TenantModel

from .status import StudentStatus


class Gender(models.TextChoices):
    MALE = "male", "Male"
    FEMALE = "female", "Female"
    OTHER = "other", "Other"


class Relation(models.TextChoices):
    FATHER = "father", "Father"
    MOTHER = "mother", "Mother"
    GUARDIAN = "guardian", "Guardian"
    OTHER = "other", "Other"


class Guardian(TenantModel):
    """A parent or guardian. Stored per institute; does not log in."""

    full_name = models.CharField(max_length=200)
    phone = models.CharField(max_length=15, help_text="10-digit mobile number.")
    alt_phone = models.CharField("alternate phone", max_length=15, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)

    class Meta:
        ordering = ["full_name"]
        indexes = [models.Index(fields=["institute", "phone"], name="students_guardian_phone")]

    def __str__(self):
        return self.full_name


class Student(TenantModel):
    admission_number = models.CharField(max_length=50)
    full_name = models.CharField(max_length=200, help_text="As written in official records.")
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=Gender.choices, blank=True)
    # Plain text for now; a Class table and per-year enrolment come before fees (docs/TODO.md).
    class_name = models.CharField("class", max_length=50)
    section = models.CharField(max_length=20, blank=True)
    admission_date = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    address = models.TextField(blank=True)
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
                violation_error_message="This admission number is already used in this institute.",
            ),
        ]
        indexes = [
            models.Index(fields=["institute", "status", "class_name"], name="students_status_class"),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.admission_number})"

    def get_absolute_url(self):
        return reverse("students:detail", args=[self.pk])

    @property
    def class_section(self):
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
        PREVIEW = "preview", "Waiting for confirmation"
        IMPORTED = "imported", "Imported"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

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
