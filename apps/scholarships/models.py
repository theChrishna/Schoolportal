"""
Scholarships: records only. The portal does not collect, hold or send money; it records
that money was paid out and later paid back. Money uses DecimalField (never float).
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel

from .status import ApplicationStatus, ConditionStatus

MONEY = {"max_digits": 12, "decimal_places": 2}
POSITIVE = [MinValueValidator(Decimal("0.01"))]


class Scheme(TenantModel):
    name = models.CharField(_("name of the scheme"), max_length=200)
    code = models.CharField(_("short code"), max_length=20,
                            help_text=_("Used in the scholarship list file, for example POSTMATRIC."))
    funder = models.CharField(_("who gives the money"), max_length=200, blank=True,
                              help_text=_("For example: State Government"))
    rules = models.TextField(_("rules of the scheme"), blank=True,
                             help_text=_("The terms from the sanction letter, including the rule for paying back."))
    contact_person = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=_("person in charge"),
                                       on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    requires_exam = models.BooleanField(_("the student must sit the university exam"), default=True)
    allow_excused = models.BooleanField(
        _("allow 'Excused' for students absent from the exam"), default=False,
        help_text=_("Off for now: every absent student must pay back."),
    )
    undertaking_blocks_approval = models.BooleanField(
        _("approval needs a checked signed undertaking"), default=False,
        help_text=_("When off, a missing undertaking only shows a warning."),
    )
    is_active = models.BooleanField(_("in use"), default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["institute", "code"], name="scholarships_scheme_code_unique"),
        ]

    def __str__(self):
        return self.name


class Application(TenantModel):
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="scholarship_applications")
    scheme = models.ForeignKey(Scheme, on_delete=models.PROTECT, related_name="applications")
    academic_year = models.ForeignKey("academics.AcademicYear", verbose_name=_("academic year"),
                                      on_delete=models.PROTECT, related_name="scholarship_applications")
    status = models.CharField(max_length=20, choices=ApplicationStatus.choices, default=ApplicationStatus.APPLIED)
    status_changed_at = models.DateTimeField(default=timezone.now)
    applied_on = models.DateField(_("date of application"), null=True, blank=True)
    amount_sanctioned = models.DecimalField(_("amount sanctioned"), null=True, blank=True, validators=POSITIVE, **MONEY)
    sanction_reference = models.CharField(_("sanction letter number"), max_length=100, blank=True)
    undertaking = models.ForeignKey("documents.StudentDocument", verbose_name=_("signed undertaking"),
                                    on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-academic_year__name", "student__full_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "scheme", "academic_year"],
                condition=~Q(status=ApplicationStatus.CANCELLED),
                name="scholarships_one_application_per_year",
                violation_error_message=_("This student already has an application for this scheme and year."),
            ),
        ]

    def __str__(self):
        return f"{self.student.full_name} – {self.scheme} {self.academic_year}"

    def get_absolute_url(self):
        return reverse("scholarships:detail", args=[self.pk])

    @property
    def net_paid(self):
        totals = self.payments.aggregate(
            paid=Sum("amount", filter=Q(kind=Payment.Kind.PAYMENT)),
            reversed=Sum("amount", filter=Q(kind=Payment.Kind.REVERSAL)),
        )
        return (totals["paid"] or Decimal("0")) - (totals["reversed"] or Decimal("0"))

    @property
    def first_paid_on(self):
        first = self.payments.filter(kind=Payment.Kind.PAYMENT, reversed_by__isnull=True).order_by("paid_on").first()
        return first.paid_on if first else None

    @property
    def undertaking_ok(self):
        """A signed undertaking is linked and its latest copy is not marked not acceptable."""
        v = self.undertaking.current_version if self.undertaking_id else None
        return v is not None and v.status != "rejected"

    @property
    def undertaking_checked(self):
        v = self.undertaking.current_version if self.undertaking_id else None
        return v is not None and v.status == "verified"


class Payment(TenantModel):
    """A record that scholarship money was paid out. Never changed; mistakes get a reversal entry."""

    class Kind(models.TextChoices):
        PAYMENT = "payment", _("Payment")
        REVERSAL = "reversal", _("Correction of a mistake")

    class Route(models.TextChoices):
        UNKNOWN = "unknown", _("Not known")
        DIRECT = "direct_to_student", _("Straight to the student's bank account")
        VIA_INSTITUTE = "via_institute", _("Through the institute")

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="payments")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PAYMENT)
    amount = models.DecimalField(_("amount"), validators=POSITIVE, **MONEY)
    paid_on = models.DateField(_("date of payment"))
    reference = models.CharField(_("reference number"), max_length=100, blank=True,
                                 help_text=_("For example the transaction or sanction number."))
    route = models.CharField(_("how the money went"), max_length=20, choices=Route.choices, default=Route.UNKNOWN)
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by")
    reason = models.TextField(_("why"), blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["paid_on", "recorded_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="scholarships_payment_amount_positive"),
            models.CheckConstraint(
                condition=Q(kind="payment", reverses__isnull=True)
                | (Q(kind="reversal", reverses__isnull=False) & ~Q(reason="")),
                name="scholarships_payment_reversal_complete",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Payment records are never changed; add a correction instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Payment records are never deleted; add a correction instead.")


class StatusEntry(TenantModel):
    """History of every status change, for both tracks. Rows are only ever added."""

    class Track(models.TextChoices):
        APPLICATION = "application", _("Scholarship")
        EXAM = "exam", _("Exam")

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="status_entries")
    condition = models.ForeignKey("scholarships.ExamCondition", on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="status_entries")
    track = models.CharField(max_length=20, choices=Track.choices, default=Track.APPLICATION)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    reason = models.TextField(blank=True)
    is_correction = models.BooleanField(default=False)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-changed_at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Status history is never changed.")
        super().save(*args, **kwargs)

    @property
    def to_status_label(self):
        return status_label(self.track, self.to_status)


def status_label(track, value):
    """The plain word for a status code of either track."""
    from . import status

    choices = status.ApplicationStatus if track == StatusEntry.Track.APPLICATION else getattr(status, "ConditionStatus", None)
    try:
        return choices(value).label
    except (TypeError, ValueError):
        return value


class ExamCondition(TenantModel):
    """A paid scholarship's rule that the student must sit one exam."""

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="conditions")
    exam = models.ForeignKey("exams.Exam", on_delete=models.PROTECT, related_name="scholarship_conditions")
    status = models.CharField(max_length=20, choices=ConditionStatus.choices, default=ConditionStatus.EXAM_PENDING)
    status_changed_at = models.DateTimeField(default=timezone.now)
    amount_due = models.DecimalField(_("amount to pay back"), null=True, blank=True, validators=POSITIVE, **MONEY)
    due_confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name="+")
    due_confirmed_at = models.DateTimeField(null=True, blank=True)
    added_by_hand = models.BooleanField(default=False)
    added_reason = models.TextField(blank=True)
    # Marked "Absent from exam" by the chairman or head (e.g. the student left before the exam).
    # Attendance sheets never overwrite such a mark; "Correct a mistake" undoes it.
    marked_absent_by_hand = models.BooleanField(default=False)

    class Meta:
        ordering = ["exam__start_date"]
        constraints = [
            models.UniqueConstraint(fields=["application", "exam"], name="scholarships_one_condition_per_exam"),
        ]

    def __str__(self):
        return f"{self.application} – {self.exam}"

    @property
    def paid_back(self):
        totals = self.repayments.aggregate(
            paid=Sum("amount", filter=Q(kind=Repayment.Kind.REPAYMENT)),
            reversed=Sum("amount", filter=Q(kind=Repayment.Kind.REVERSAL)),
        )
        return (totals["paid"] or Decimal("0")) - (totals["reversed"] or Decimal("0"))

    @property
    def balance(self):
        return (self.amount_due or Decimal("0")) - self.paid_back


class Repayment(TenantModel):
    """A record that money was paid back. Never changed; mistakes get a reversal entry."""

    class Kind(models.TextChoices):
        REPAYMENT = "repayment", _("Paid back")
        REVERSAL = "reversal", _("Correction of a mistake")

    condition = models.ForeignKey(ExamCondition, on_delete=models.PROTECT, related_name="repayments")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.REPAYMENT)
    amount = models.DecimalField(_("amount"), validators=POSITIVE, **MONEY)
    paid_on = models.DateField(_("date paid back"))
    reference = models.CharField(_("receipt or reference number"), max_length=100, blank=True)
    proof_document = models.ForeignKey("documents.StudentDocument", verbose_name=_("proof"),
                                       on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by")
    reason = models.TextField(_("why"), blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["paid_on", "recorded_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="scholarships_repayment_amount_positive"),
            # "Paid back" needs a reference number or a proof document.
            models.CheckConstraint(
                condition=Q(kind="reversal") | ~Q(reference="") | Q(proof_document__isnull=False),
                name="scholarships_repayment_needs_reference_or_proof",
            ),
            models.CheckConstraint(
                condition=Q(kind="repayment", reverses__isnull=True)
                | (Q(kind="reversal", reverses__isnull=False) & ~Q(reason="")),
                name="scholarships_repayment_reversal_complete",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Paying-back records are never changed; add a correction instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Paying-back records are never deleted; add a correction instead.")


class ScholarshipImport(TenantModel):
    """One uploaded scholarship list, between "check" and "save". Rows are cleared after 24 hours."""

    class State(models.TextChoices):
        PREVIEW = "preview", _("Checked, not saved yet")
        IMPORTED = "imported", _("Saved")
        CANCELLED = "cancelled", _("Cancelled")
        EXPIRED = "expired", _("Too old, not saved")

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    file_name = models.CharField(max_length=255)
    state = models.CharField(max_length=20, choices=State.choices, default=State.PREVIEW)
    rows = models.JSONField(default=list, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.file_name
