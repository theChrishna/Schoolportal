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
        AGREED = "agreed", _("Fee agreed at admission")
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
    # Set for "Fee agreed at admission": the agreement this reduction comes from (apps/fees/agreements.py).
    agreement = models.ForeignKey("FeeAgreement", on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="concessions")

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
        AGREED_EXTRA = "agreed_extra", _("Agreed extra")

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
    agreement = models.ForeignKey("FeeAgreement", on_delete=models.PROTECT, null=True, blank=True, related_name="entries")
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


# --- Fees agreed at admission (apps/fees/agreements.py) ----------------------------------------------------------------


class AgreedFeeRule(TenantModel):
    """
    From a date: an agreed total up to this much less than the standard total (per student, per year) takes effect at
    once; a higher total up to `higher_up_to` more, too. More than that waits for approval by another person.
    No rule saved = ₹0 for both: everything waits (draft, docs/TODO.md).
    """

    effective_from = models.DateField(_("from"))
    approve_up_to = models.DecimalField(_("takes effect at once up to (₹ less for one student in a year)"),
                                        validators=[MinValueValidator(Decimal("0"))], **MONEY)
    higher_up_to = models.DecimalField(_("a higher total takes effect at once up to (₹ more for one student in a year)"),
                                       validators=[MinValueValidator(Decimal("0"))], default=Decimal("0"), **MONEY)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-effective_from"]
        constraints = [models.UniqueConstraint(fields=["institute", "effective_from"], name="fees_agreed_rule_one_per_day")]


class FeeAgreement(TenantModel):
    """
    The total fee for one student for one year, agreed at admission (or changed later on the Fees tab).
    - basis "structure": same as the fee structure. No amounts are fixed: the student pays the fee structure, and follows
      it if it is corrected. Kept so reports can tell it apart from a negotiated amount.
    - basis "agreed": a negotiated total. The agreed amount of every charged instalment of every kind of fee is stored
      (FeeAgreementLine with an instalment, never changed); the ledger charges exactly those amounts.
    Agreements made before the single total (split "older") have one line per kind of fee and keep the old rule.
    Status moves forward only: waiting → approved / refused; approved → replaced (by a newer agreement).
    """

    class Basis(models.TextChoices):
        STRUCTURE = "structure", _("Same as the fee structure")
        AGREED = "agreed", _("Agreed amount")

    class Split(models.TextChoices):
        AUTO = "auto", _("Split by the portal")
        BY_KIND = "by_kind", _("Chosen by kind of fee")
        OLDER = "older", _("Older agreement, by kind of fee")

    class Reason(models.TextChoices):
        STAFF_WARD = "staff_ward", _("Child of a staff member")
        SIBLING = "sibling", _("Brother or sister in the institute")
        AGREED = "agreed", _("Agreed with the family")
        OTHER = "other", _("Other")

    class Status(models.TextChoices):
        WAITING = "waiting", _("Waiting for approval")
        APPROVED = "approved", _("Approved")
        REFUSED = "refused", _("Refused")
        REPLACED = "replaced", _("Replaced by a newer agreed fee")

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="fee_agreements")
    year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="+")
    basis = models.CharField(_("basis"), max_length=10, choices=Basis.choices, default=Basis.AGREED)
    split = models.CharField(_("split"), max_length=8, choices=Split.choices, default=Split.AUTO)
    reason_kind = models.CharField(_("why"), max_length=12, choices=Reason.choices, blank=True)
    reason = models.TextField(_("more about why"), blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING)
    total_standard = models.DecimalField(**MONEY)
    total_agreed = models.DecimalField(**MONEY)
    less = models.DecimalField(**MONEY)  # all the reductions together
    more = models.DecimalField(**MONEY)  # all the increases together
    limit = models.DecimalField(**MONEY)  # the limits in force when it was agreed
    higher_limit = models.DecimalField(default=Decimal("0"), **MONEY)
    needs_approval = models.BooleanField()
    agreed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    agreed_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)
    replaces = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="replaced_by")

    class Meta:
        ordering = ["-agreed_at"]
        indexes = [models.Index(fields=["institute", "year", "status"], name="fees_agreement_status")]
        constraints = [
            # At most one agreed fee in force, and at most one waiting, per student and year.
            models.UniqueConstraint(fields=["student", "year"], condition=Q(status="approved"), name="fees_agreement_one_in_force"),
            models.UniqueConstraint(fields=["student", "year"], condition=Q(status="waiting"), name="fees_agreement_one_waiting"),
        ]

    def __str__(self):
        return f"{self.student} {self.year.name}: {self.total_standard} → {self.total_agreed}"

    @property
    def difference(self):
        return self.total_agreed - self.total_standard

    @property
    def auto_approved(self):
        return self.status in (self.Status.APPROVED, self.Status.REPLACED) and not self.needs_approval

    @property
    def at_structure(self):
        return self.basis == self.Basis.STRUCTURE

    @property
    def by_instalment(self):
        """The amounts of every instalment are stored (every agreed total made since the single total)."""
        return self.basis == self.Basis.AGREED and self.split != self.Split.OLDER


class FeeAgreementLine(TenantModel):
    """
    One instalment of one kind of fee of an agreed total: the standard and the agreed amount. Older agreements have one
    line per kind of fee for the year (no instalment). Never changed or deleted.
    """

    agreement = models.ForeignKey(FeeAgreement, on_delete=models.PROTECT, related_name="lines")
    rate = models.ForeignKey(FeeRate, on_delete=models.PROTECT, related_name="+")
    head = models.ForeignKey(FeeHead, on_delete=models.PROTECT, related_name="+")
    instalment = models.ForeignKey(Instalment, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    standard = models.DecimalField(_("standard fee"), **MONEY)
    agreed = models.DecimalField(_("agreed fee"), validators=[MinValueValidator(Decimal("0"))], **MONEY)

    class Meta:
        ordering = ["instalment__due_date", "head__position", "head__name"]
        constraints = [models.CheckConstraint(condition=Q(agreed__gte=0), name="fees_agreement_line_not_negative")]

    @property
    def difference(self):
        return self.agreed - self.standard

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Agreed fee lines are never changed; agree a new fee instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Agreed fee lines are never deleted.")
