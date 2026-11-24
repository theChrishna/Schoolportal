"""
Fee structure and fee charges. Every change goes through here (with the activity log).

Rules (agreed for step 7):
- Instalments are rounded to whole rupees; whatever is left over goes on the last instalment.
- A student who joins during the year is charged only instalments due on or after the joining date
  (date of admission). The head can add an earlier one by hand, with a reason (Fees tab).
- Charges are never changed. Correcting a fee adds "Correction of the fee" entries.
- No GST for now.
"""

import calendar
import datetime
from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.academics.models import AcademicYear
from apps.core import audit
from apps.students.models import Student
from apps.students.status import StudentStatus

from .models import Charge, FeeRate, Instalment, InstalmentPlan, OptionalFee

RUPEE = Decimal("1")


class NotAllowed(Exception):
    pass


# --- Instalment plans ---------------------------------------------------------------------------------

PATTERNS = OrderedDict([
    ("one", (1, gettext_lazy("One payment"))),
    ("two", (2, gettext_lazy("Two instalments (every 6 months)"))),
    ("three", (3, gettext_lazy("Three instalments (every 4 months)"))),
    ("four", (4, gettext_lazy("Four instalments (every 3 months)"))),
    ("monthly", (12, gettext_lazy("Every month (12 instalments)"))),
    ("custom", (1, gettext_lazy("Other: start with one date, then change the dates and shares"))),
])


def add_months(day, months):
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def equal_shares(n):
    """n shares of 100 % with two decimals; the last one takes what is left over."""
    base = (Decimal(100) / n).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return [base] * (n - 1) + [Decimal(100) - base * (n - 1)]


NAMED = [gettext_lazy("First instalment"), gettext_lazy("Second instalment"), gettext_lazy("Third instalment"),
         gettext_lazy("Fourth instalment")]


def instalment_label(number, total):
    if total == 1:
        return _("Whole year")
    if total <= 4:
        return str(NAMED[number - 1])
    return _("Instalment %(number)s") % {"number": number}


@transaction.atomic
def create_plan(*, request, year, name, pattern, first_due):
    if year.is_closed:
        raise NotAllowed(_("%(year)s is closed.") % {"year": year.name})
    n = PATTERNS[pattern][0]
    plan = InstalmentPlan.objects.create(year=year, name=name)
    months = 12 // n
    for number, share in enumerate(equal_shares(n), start=1):
        Instalment.objects.create(plan=plan, number=number, label=instalment_label(number, n),
                                  due_date=add_months(first_due, months * (number - 1)), share=share)
    audit.record("instalment_plan_added", request=request, target=plan, changes={"year": year.name, "instalments": n})
    return plan


def plan_is_locked(plan):
    return Charge.objects.filter(instalment__plan=plan).exists()


def plan_problems(plan):
    instalments = list(plan.instalments.all())
    problems = []
    if not instalments:
        problems.append(_("The plan “%(plan)s” has no instalments.") % {"plan": plan.name})
    elif sum(i.share for i in instalments) != 100:
        problems.append(_("The shares of the plan “%(plan)s” add up to %(total)s %%, not 100 %%.") % {
            "plan": plan.name, "total": sum(i.share for i in instalments)})
    return problems


# --- Splitting a year's fee into instalments --------------------------------------------------------------


def split(amount, instalments):
    """[(instalment, amount)]: whole rupees, the remainder on the last instalment."""
    instalments = list(instalments)
    parts, given = [], Decimal(0)
    for i in instalments[:-1]:
        part = (amount * i.share / 100).quantize(RUPEE, rounding=ROUND_HALF_UP)
        parts.append((i, part))
        given += part
    if instalments:
        parts.append((instalments[-1], amount - given))
    return parts


def joining_date(student, year):
    """The date from which a student is charged in this year (None = the whole year)."""
    d = student.admission_date
    if d and year.start_date and year.start_date < d <= (year.end_date or d):
        return d
    return None


# --- Creating the fee charges -----------------------------------------------------------------------------


def students_for(year, school_class):
    return (Student.objects.in_classes([school_class], year=year).filter(status=StudentStatus.ACTIVE)
            .order_by("full_name"))


def plan_charges(*, year, school_class, students=None):
    """
    Works out the charges to create for a class (or some students of it). Saves nothing.
    Returns (summary, errors).
    """
    errors = []
    if year.is_closed:
        errors.append(_("%(year)s is closed.") % {"year": year.name})
    rates = list(FeeRate.objects.filter(year=year, school_class=school_class)
                 .select_related("head", "plan").prefetch_related("plan__instalments"))
    if not rates:
        errors.append(_("There are no fees for %(class)s in %(year)s yet.") % {"class": school_class.name, "year": year.name})
    for rate in rates:
        errors += plan_problems(rate.plan)
    students = list(students if students is not None else students_for(year, school_class))
    takers = set(OptionalFee.objects.filter(year=year, head__in=[r.head for r in rates if r.head.is_optional])
                 .values_list("student_id", "head_id"))
    done = set(Charge.objects.filter(kind=Charge.Kind.FEE, rate__in=rates, student__in=students)
               .values_list("student_id", "rate_id", "instalment_id"))
    rows, per_head, joiners = [], OrderedDict(), []
    already = 0
    for student in students:
        joined = joining_date(student, year)
        skipped = []
        for rate in rates:
            if rate.head.is_optional and (student.pk, rate.head_id) not in takers:
                continue
            for instalment, amount in split(rate.amount, rate.plan.instalments.all()):
                if (student.pk, rate.pk, instalment.pk) in done:
                    already += 1
                    continue
                if joined and instalment.due_date < joined:
                    skipped.append(instalment)
                    continue
                if amount <= 0:
                    continue
                rows.append({"student": student, "rate": rate, "instalment": instalment, "amount": amount})
                per_head[rate.head.name] = per_head.get(rate.head.name, Decimal(0)) + amount
        if skipped:
            joiners.append({"student": student, "joined": joined, "count": len(skipped)})
    summary = {
        "year": year, "school_class": school_class, "rates": rates, "rows": rows,
        "students": len({r["student"].pk for r in rows}), "student_total": len(students),
        "count": len(rows), "total": sum((r["amount"] for r in rows), Decimal(0)),
        "per_head": list(per_head.items()), "already": already, "joiners": joiners,
    }
    if not errors and not rows:
        errors.append(_("There is nothing new to charge: every fee of this class has already been charged."))
    return summary, errors


def _write_charges(user, year, rows):
    for row in rows:
        rate, instalment = row["rate"], row["instalment"]
        Charge.objects.create(student=row["student"], year=year, kind=Charge.Kind.FEE, head=rate.head, rate=rate,
                              instalment=instalment, label=f"{rate.head.name} – {instalment.label}",
                              due_date=instalment.due_date, amount=row["amount"], created_by=user)
    _follow_concessions(user, year, {row["student"] for row in rows})


@transaction.atomic
def create_charges(*, request, year, school_class):
    summary, errors = plan_charges(year=year, school_class=school_class)
    if errors:
        raise NotAllowed(errors[0])
    _write_charges(request.user, year, summary["rows"])
    audit.record("fee_charges_created", request=request, changes={
        "year": year.name, "class": school_class.name, "charges": summary["count"],
        "students": summary["students"], "total": str(summary["total"])})
    return summary


def charge_student(*, request, student, year, school_class):
    """
    Charge one student (for example when they are admitted) with the same rules as "Create the fee charges":
    never twice, and a mid-year joiner only for instalments due on or after the date of admission.
    Returns the summary, or None when the class has no fees for the year yet (nothing is charged then).
    """
    summary, errors = plan_charges(year=year, school_class=school_class, students=[student])
    if errors or not summary["rows"]:
        return None
    _write_charges(request.user, year, summary["rows"])
    audit.record("fee_charges_created", request=request, target=student, changes={
        "year": year.name, "class": school_class.name, "charges": summary["count"], "students": 1,
        "total": str(summary["total"]), "at_admission": True})
    return summary


def _follow_concessions(user, year, students):
    """Approved concessions (and agreed extras) follow the fee when it is charged or corrected."""
    from .accounts import apply_concessions
    from .agreements import apply_extras
    from .models import Concession, FeeAgreement

    ids = [s.pk for s in students]
    with_concession = set(Concession.objects.filter(year=year, status=Concession.Status.APPROVED,
                                                    student__in=ids).values_list("student_id", flat=True))
    with_extra = set(FeeAgreement.objects.filter(year=year, status=FeeAgreement.Status.APPROVED,
                                                 basis=FeeAgreement.Basis.AGREED, student__in=ids)
                     .values_list("student_id", flat=True))
    for student in students:
        if student.pk in with_concession or student.pk in with_extra:  # an agreed total may reduce a corrected fee
            apply_concessions(user=user, student=student, year=year)
        if student.pk in with_extra:
            apply_extras(user=user, student=student, year=year)


# --- Correcting the fee of a class after charges exist -------------------------------------------------------


def plan_correction(*, rate, new_amount):
    """What changes for each student already charged under `rate` if the fee becomes `new_amount`."""
    new_parts = dict((i.pk, a) for i, a in split(new_amount, rate.plan.instalments.all()))
    cancelled = set(Charge.objects.filter(rate=rate, kind=Charge.Kind.CANCELLED)
                    .values_list("student_id", "instalment_id"))
    concession = set(Charge.objects.filter(rate=rate, kind=Charge.Kind.CONCESSION)
                     .values_list("student_id", "instalment_id"))
    charged = set(Charge.objects.filter(rate=rate, kind=Charge.Kind.FEE).values_list("student_id", "instalment_id"))
    fee_only = {(row["student_id"], row["instalment_id"]): row["total"] for row in
                Charge.objects.filter(rate=rate, kind__in=[Charge.Kind.FEE, Charge.Kind.CORRECTION])
                .values("student_id", "instalment_id").annotate(total=Sum("amount")).order_by()}
    rows = []
    for key in sorted(charged):
        if key in cancelled:
            continue  # nothing is owed for a cancelled instalment
        diff = new_parts.get(key[1], Decimal(0)) - fee_only.get(key, Decimal(0))
        if diff:
            rows.append({"student_id": key[0], "instalment_id": key[1], "diff": diff, "has_concession": key in concession})
    return rows


@transaction.atomic
def correct_rate(*, request, rate, new_amount, reason):
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    if new_amount <= 0:
        raise NotAllowed(_("The fee must be more than 0."))
    rows = plan_correction(rate=rate, new_amount=new_amount)
    instalments = {i.pk: i for i in rate.plan.instalments.all()}
    students = {s.pk: s for s in Student.objects.filter(pk__in={r["student_id"] for r in rows})}
    for r in rows:
        instalment = instalments[r["instalment_id"]]
        Charge.objects.create(student=students[r["student_id"]], year=rate.year, kind=Charge.Kind.CORRECTION,
                              head=rate.head, rate=rate, instalment=instalment,
                              label=f"{rate.head.name} – {instalment.label}", due_date=instalment.due_date,
                              amount=r["diff"], reason=reason, created_by=request.user)
    old = rate.amount
    rate.amount = new_amount
    rate.save(update_fields=["amount", "updated_at"])
    _follow_concessions(request.user, rate.year, students.values())
    audit.record("fee_corrected", request=request, target=rate, changes={
        "from": str(old), "to": str(new_amount), "entries": len(rows), "reason": reason[:200]})
    return rows


# --- Copying last year's structure ------------------------------------------------------------------------


@transaction.atomic
def copy_structure(*, request, from_year, to_year):
    if from_year == to_year:
        raise NotAllowed(_("Choose two different years."))
    if not (from_year.dates_set and to_year.dates_set):
        raise NotAllowed(_("Fill in the first and last day of both years first."))
    if to_year.is_closed:
        raise NotAllowed(_("%(year)s is closed.") % {"year": to_year.name})
    if FeeRate.objects.filter(year=to_year).exists() or InstalmentPlan.objects.filter(year=to_year).exists():
        raise NotAllowed(_("%(year)s already has fees or instalment plans. Copying is only for an empty year.") % {
            "year": to_year.name})
    months = (to_year.start_date.year - from_year.start_date.year) * 12 + to_year.start_date.month - from_year.start_date.month
    plans = {}
    for plan in InstalmentPlan.objects.filter(year=from_year).prefetch_related("instalments"):
        new = InstalmentPlan.objects.create(year=to_year, name=plan.name)
        for i in plan.instalments.all():
            Instalment.objects.create(plan=new, number=i.number, label=i.label, share=i.share,
                                      due_date=add_months(i.due_date, months))
        plans[plan.pk] = new
    rates = 0
    for rate in FeeRate.objects.filter(year=from_year, school_class__is_active=True, head__is_active=True):
        FeeRate.objects.create(year=to_year, school_class=rate.school_class, head=rate.head, amount=rate.amount,
                               plan=plans[rate.plan_id])
        rates += 1
    audit.record("fee_structure_copied", request=request, changes={
        "from": from_year.name, "to": to_year.name, "plans": len(plans), "fees": rates})
    return len(plans), rates


def open_years():
    return AcademicYear.objects.filter(is_closed=False)
