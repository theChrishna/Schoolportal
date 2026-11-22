"""
Fee structure and fee charges.

- FeeHead: a kind of fee (Tuition, Exam, Transport...). "Everyone pays" or "only students who take it".
- InstalmentPlan + Instalment: when the fee is due during one academic year, and what share each time.
- FeeRate: for one year, class and fee head: the amount for the whole year and the instalment plan.
- OptionalFee: which students take an optional fee (Transport, Hostel) in a year.
- Charge: what a student owes. Never changed or deleted; corrections are new entries.
  A positive amount adds to what the student owes; a negative amount takes away from it.

Money is DecimalField (never float). No GST for now.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel

MONEY = {"max_digits": 12, "decimal_places": 2}


class FeeHead(TenantModel):
    class Who(models.TextChoices):
        EVERYONE = "everyone", _("Every student of the class")
        OPTIONAL = "optional", _("Only students who take it")

    name = models.CharField(_("name of the fee"), max_length=100, help_text=_("For example: Tuition fee"))
    who_pays = models.CharField(_("who pays it"), max_length=10, choices=Who.choices, default=Who.EVERYONE,
                                help_text=_("Transport and hostel fees are usually “Only students who take it”."))
    position = models.PositiveSmallIntegerField(_("position in lists"), default=100)
    is_active = models.BooleanField(_("in use"), default=True)

    class Meta:
        ordering = ["position", "name"]
        constraints = [models.UniqueConstraint(fields=["institute", "name"], name="fees_head_name_unique")]

    def __str__(self):
        return self.name

    @property
    def is_optional(self):
        return self.who_pays == self.Who.OPTIONAL


class InstalmentPlan(TenantModel):
    year = models.ForeignKey("academics.AcademicYear", verbose_name=_("academic year"), on_delete=models.PROTECT,
                             related_name="instalment_plans")
    name = models.CharField(_("name of the plan"), max_length=100, help_text=_("For example: Two instalments"))

    class Meta:
        ordering = ["year__name", "name"]
        constraints = [models.UniqueConstraint(fields=["year", "name"], name="fees_plan_name_unique")]

    def __str__(self):
        return f"{self.name} ({self.year.name})"

    @property
    def shares_ok(self):
        return sum(i.share for i in self.instalments.all()) == 100


class Instalment(TenantModel):
    plan = models.ForeignKey(InstalmentPlan, on_delete=models.CASCADE, related_name="instalments")
    number = models.PositiveSmallIntegerField(_("number"))
    label = models.CharField(_("name"), max_length=50, help_text=_("For example: First instalment"))
    due_date = models.DateField(_("last day to pay"))
    share = models.DecimalField(_("share of the year's fee (%)"), max_digits=5, decimal_places=2,
                                validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(100)])

    class Meta:
        ordering = ["plan", "number"]
        constraints = [models.UniqueConstraint(fields=["plan", "number"], name="fees_instalment_unique")]

    def __str__(self):
        return self.label


class FeeRate(TenantModel):
    year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="fee_rates")
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.PROTECT, related_name="fee_rates")
    head = models.ForeignKey(FeeHead, on_delete=models.PROTECT, related_name="rates")
    amount = models.DecimalField(_("fee for the whole year"), **MONEY)
    plan = models.ForeignKey(InstalmentPlan, verbose_name=_("instalment plan"), on_delete=models.PROTECT,
                             related_name="rates")

    class Meta:
        ordering = ["school_class__position", "head__position"]
        constraints = [
            models.UniqueConstraint(fields=["year", "school_class", "head"], name="fees_rate_unique"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="fees_rate_amount_positive"),
        ]

    def __str__(self):
        return f"{self.school_class.name} – {self.head.name} ({self.year.name})"

    @property
    def is_charged(self):
        return self.charges.exists()


class OptionalFee(TenantModel):
    """This student takes this optional fee (Transport, Hostel...) in this year."""

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="optional_fees")
    year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="+")
    head = models.ForeignKey(FeeHead, on_delete=models.PROTECT, related_name="takers")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "year", "head"], name="fees_optional_unique")]


class Concession(TenantModel):
    """
    A reduction of a student's fee for one year. Asked for, then approved or refused by the
    chairman or head. Once approved, concession entries (negative charges) are added; they
    follow the fee if it is corrected or charged later. Ending a concession takes them off again.
    """

    class Kind(models.TextChoices):
        SIBLING = "sibling", _("Brother or sister in the institute")
        STAFF_WARD = "staff_ward", _("Child of a staff member")
        RTE = "rte", _("RTE (Right to Education): whole fee waived")
        OTHER = "other", _("Other")

    class Status(models.TextChoices):
        ASKED = "asked", _("Waiting for approval")
        APPROVED = "approved", _("Approved")
        REFUSED = "refused", _("Refused")
        ENDED = "ended", _("Ended")

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="concessions")
    year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(_("kind of concession"), max_length=12, choices=Kind.choices)
    head = models.ForeignKey(FeeHead, verbose_name=_("for which fee"), on_delete=models.PROTECT, null=True, blank=True,
                             related_name="+", help_text=_("Leave empty for all fees."))
    percent = models.DecimalField(_("share of the fee taken off (%)"), max_digits=5, decimal_places=2, null=True,
                                  blank=True, validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(100)])
    amount = models.DecimalField(_("amount taken off for the whole year"), null=True, blank=True, **MONEY)
    reason = models.TextField(_("why"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ASKED)
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    asked_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(_("note"), blank=True)

    class Meta:
        ordering = ["-asked_at"]
        constraints = [
            # Either a share (%) or an amount, never both, never neither.
            models.CheckConstraint(condition=(Q(percent__isnull=False) & Q(amount__isnull=True))
                                   | (Q(percent__isnull=True) & Q(amount__gt=0)), name="fees_concession_percent_or_amount"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.year.name})"

    @property
    def what(self):
        fee = self.head.name if self.head_id else _("all fees")
        if self.percent is not None:
            return _("%(percent)s%% of %(fee)s") % {"percent": f"{self.percent.normalize():f}", "fee": fee}
        return _("₹%(amount)s off %(fee)s for the year") % {"amount": f"{self.amount:,.2f}", "fee": fee}


class LateFineRule(TenantModel):
    """One rule per year: a fixed fine per late instalment after the grace days, up to a limit per student."""

    year = models.OneToOneField("academics.AcademicYear", on_delete=models.PROTECT, related_name="late_fine_rule")
    grace_days = models.PositiveSmallIntegerField(_("days allowed after the last day to pay"), default=15)
    amount = models.DecimalField(_("fine for each late instalment"), validators=[MinValueValidator(Decimal("1"))],
                                 **MONEY)
    cap = models.DecimalField(_("most fine for one student in the year"), validators=[MinValueValidator(Decimal("1"))],
                              **MONEY)

    def __str__(self):
        return f"{self.year.name}: {self.amount} after {self.grace_days} days, at most {self.cap}"


class Charge(TenantModel):
    """What a student owes. Never changed or deleted: corrections are new entries."""

    class Kind(models.TextChoices):
        FEE = "fee", _("Fee")
        LATE_FINE = "late_fine", _("Late fine")
        CONCESSION = "concession", _("Concession")
        CORRECTION = "correction", _("Correction of the fee")
        CANCELLED = "cancelled", _("Cancelled instalment")

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="charges")
    year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="charges")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.FEE)
    head = models.ForeignKey(FeeHead, on_delete=models.PROTECT, null=True, blank=True, related_name="charges")
    rate = models.ForeignKey(FeeRate, on_delete=models.PROTECT, null=True, blank=True, related_name="charges")
    instalment = models.ForeignKey(Instalment, on_delete=models.PROTECT, null=True, blank=True, related_name="charges")
    label = models.CharField(_("what for"), max_length=200)
    due_date = models.DateField(_("last day to pay"))
    amount = models.DecimalField(_("amount"), **MONEY,
                                 help_text=_("More than 0 adds to what the student owes; less than 0 takes away."))
    reason = models.TextField(_("why"), blank=True)
    concession = models.ForeignKey(Concession, on_delete=models.PROTECT, null=True, blank=True, related_name="entries")
    fine_for = models.DateField(_("late fine for the instalment due on"), null=True, blank=True)
    added_by_hand = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["due_date", "recorded_at", "pk"]
        indexes = [models.Index(fields=["institute", "year", "due_date"], name="fees_charge_year_due")]
        constraints = [
            models.CheckConstraint(condition=~Q(amount=0), name="fees_charge_amount_not_zero"),
            # The same instalment of the same fee is charged only once.
            models.UniqueConstraint(fields=["student", "rate", "instalment"], condition=Q(kind="fee"),
                                    name="fees_charge_once"),
        ]

    def __str__(self):
        return f"{self.label}: {self.amount}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Fee charges are never changed; add a correction instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Fee charges are never deleted; add a correction instead.")
