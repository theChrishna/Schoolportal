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
