"""
A student's fees for a year: what is owed, concessions, cancelling and adding instalments,
students who leave, and late fines. Every write adds Charge entries (never changes them)
and goes into the activity log.

Payments (apps/finance) pay fee lines through Allocation rows: what is still owed on a line is
its charges minus what is allocated to it. A line paid for more than it now costs (after a later
concession, correction or cancellation) gives "Paid more than owed".
"""

from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit

from .models import Charge, Concession, FeeRate, LateFineRule
from .services import NotAllowed, RUPEE, joining_date, split

ZERO = Decimal(0)
# What a line costs: the fee, its corrections and an agreed extra (a fee agreed above the standard).
FEE_KINDS = (Charge.Kind.FEE, Charge.Kind.CORRECTION, Charge.Kind.AGREED_EXTRA)
# What concessions are worked out from: the fee and its corrections only, never an agreed extra.
BASE_KINDS = (Charge.Kind.FEE, Charge.Kind.CORRECTION)


# --- Reading ----------------------------------------------------------------------------------------------------


def entries(student, year):
    return (Charge.objects.filter(student=student, year=year)
            .select_related("head", "instalment", "created_by", "concession").order_by("due_date", "recorded_at", "pk"))


def total(qs):
    return qs.aggregate(t=Sum("amount"))["t"] or ZERO


def summary(student, year, today=None):
    """
    payable: the total payable for the year (every fee, correction, agreed extra and late fine, less concessions and
    cancelled instalments); paid: paid so far; balance = payable − paid (below ₹0: paid more than owed).
    owed: still to pay (lines with something left to pay); due_now / not_yet_due split it by the last
    day to pay; extra: paid more than owed (lines paid for more than they now cost).
    """
    today = today or timezone.localdate()
    qs = Charge.objects.filter(student=student, year=year)
    all_lines = lines(student, year, today)
    payable = total(qs)
    paid = sum((line["paid"] for line in all_lines), ZERO)
    return {
        "payable": payable, "balance": payable - paid, "paid_more": max(paid - payable, ZERO),
        "fees": total(qs.filter(kind__in=FEE_KINDS)),
        "concessions": total(qs.filter(kind=Charge.Kind.CONCESSION)),
        "cancelled": total(qs.filter(kind=Charge.Kind.CANCELLED)),
        "fines": total(qs.filter(kind=Charge.Kind.LATE_FINE)),
        "paid": sum((line["paid"] for line in all_lines), ZERO),
        "owed": sum((line["owed"] for line in all_lines if line["owed"] > 0), ZERO),
        "due_now": sum((line["owed"] for line in all_lines if line["owed"] > 0 and line["due_date"] <= today), ZERO),
        "not_yet_due": sum((line["owed"] for line in all_lines if line["owed"] > 0 and line["due_date"] > today), ZERO),
        "extra": sum((-line["owed"] for line in all_lines if line["owed"] < 0), ZERO),
    }


def paid_by_charge(charge_ids):
    from apps.finance.models import Allocation

    return {r["charge_id"]: r["t"] for r in Allocation.objects.filter(charge_id__in=list(charge_ids))
            .values("charge_id").annotate(t=Sum("amount")).order_by()}


def lines(student, year, today=None):
    """One line per instalment of a fee (and per late fine), with what is owed on it."""
    today = today or timezone.localdate()
    out = OrderedDict()
    for e in entries(student, year):
        # A late fine (and its cancellation) has no fee rate; it is one line per late due date.
        key = ("fine", e.fine_for) if e.rate_id is None else ("fee", e.rate_id, e.instalment_id)
        line = out.setdefault(key, {"label": e.label, "due_date": e.due_date, "kind": "fine" if key[0] == "fine" else "fee",
                                    "charged": ZERO, "concession": ZERO, "cancelled": False, "owed": ZERO, "paid": ZERO,
                                    "rate_id": e.rate_id, "instalment_id": e.instalment_id, "fine_for": e.fine_for,
                                    "charge_id": None, "year": year})
        if e.kind in (Charge.Kind.FEE, Charge.Kind.LATE_FINE) and line["charge_id"] is None:
            line["charge_id"], line["label"] = e.pk, e.label  # the line's main entry: payments point at it
        if e.kind in FEE_KINDS or e.kind == Charge.Kind.LATE_FINE:
            line["charged"] += e.amount
        elif e.kind == Charge.Kind.CONCESSION:
            line["concession"] += e.amount
        elif e.kind == Charge.Kind.CANCELLED:
            line["cancelled"] = True
        line["owed"] += e.amount
    paid = paid_by_charge(line["charge_id"] for line in out.values() if line["charge_id"])
    for line in out.values():
        line["paid"] = paid.get(line["charge_id"], ZERO)
        line["owed"] -= line["paid"]
    result = sorted(out.values(), key=lambda line: (line["due_date"], line["label"]))
    for line in result:
        line["late"] = line["owed"] > 0 and line["due_date"] < today
    return result


# --- Many students at once (fees due list, dashboards): the same per-line rule, as database totals ------------


def line_balances(year, student_ids=None):
    """
    One row per fee line of the year (one instalment of one fee, or one late fine), for every student:
    {"student_id", "due_date", "charged", "paid", "owed"}. Two grouped database queries, whatever the
    number of students. Same rule as lines(): what is owed on a line is its charges minus what is paid on it.
    """
    from django.db.models import Min

    from apps.finance.models import Allocation

    charges = Charge.objects.filter(year=year)
    allocations = Allocation.objects.filter(charge__year=year)
    if student_ids is not None:
        charges = charges.filter(student_id__in=student_ids)
        allocations = allocations.filter(charge__student_id__in=student_ids)
    key = ("student_id", "rate_id", "instalment_id", "fine_for")
    paid = {tuple(r[f"charge__{k}"] for k in key): r["t"] for r in
            allocations.values(*[f"charge__{k}" for k in key]).annotate(t=Sum("amount")).order_by()}
    out = []
    for r in charges.values(*key).annotate(charged=Sum("amount"), due_date=Min("due_date")).order_by():
        got = paid.get(tuple(r[k] for k in key), ZERO)
        out.append({"student_id": r["student_id"], "due_date": r["due_date"], "charged": r["charged"], "paid": got,
                    "owed": r["charged"] - got})
    return out


def student_balances(year, by=None, today=None, student_ids=None):
    """
    {student id: {"payable", "paid", "balance", "owed", "due", "overdue", "extra"}} for the year, from line_balances():
    payable = every charge of the year, balance = payable − paid (as summary()),
    owed = still to pay (lines with something left), due = owed on lines due by `by` (default today),
    overdue = owed on lines whose last day to pay has passed, extra = paid more than owed.
    Matches the Fees tab (summary()) for every student.
    """
    today = today or timezone.localdate()
    by = by or today
    out = {}
    for line in line_balances(year, student_ids):
        b = out.setdefault(line["student_id"], {"owed": ZERO, "due": ZERO, "overdue": ZERO, "extra": ZERO, "paid": ZERO,
                                                "payable": ZERO, "balance": ZERO})
        b["paid"] += line["paid"]
        b["payable"] += line["charged"]
        b["balance"] += line["owed"]
        if line["owed"] > 0:
            b["owed"] += line["owed"]
            if line["due_date"] <= by:
                b["due"] += line["owed"]
            if line["due_date"] < today:
                b["overdue"] += line["owed"]
        elif line["owed"] < 0:
            b["extra"] -= line["owed"]
    return out


def open_lines(student, today=None):
    """Every line still owed by the student, all years, oldest first (previous years first)."""
    from apps.academics.models import AcademicYear

    out = []
    for year in AcademicYear.objects.filter(pk__in=Charge.objects.filter(student=student).values("year")).order_by("name"):
        out += [line for line in lines(student, year, today) if line["owed"] > 0 and line["charge_id"]]
    return out


# --- Concessions ------------------------------------------------------------------------------------------------


def _fee_lines(student, year):
    """{(rate_id, instalment_id): fee + corrections} for lines that are not cancelled."""
    qs = Charge.objects.filter(student=student, year=year, rate__isnull=False)
    cancelled = set(qs.filter(kind=Charge.Kind.CANCELLED).values_list("rate_id", "instalment_id"))
    fees = {(r["rate_id"], r["instalment_id"]): r["t"] for r in
            qs.filter(kind__in=BASE_KINDS).values("rate_id", "instalment_id").annotate(t=Sum("amount")).order_by()}
    return {k: v for k, v in fees.items() if k not in cancelled}


def concession_targets(student, year):
    """{(rate_id, instalment_id): (target concession (<= 0), concession)} from the approved concessions."""
    from .models import FeeAgreement, FeeAgreementLine

    approved = list(Concession.objects.filter(student=student, year=year, status=Concession.Status.APPROVED))
    fee_lines = _fee_lines(student, year)
    rates = {r.pk: r for r in FeeRate.objects.filter(pk__in={k[0] for k in fee_lines}).prefetch_related("plan__instalments")}
    # An agreed total in force stores the agreed amount of every instalment (apps/fees/agreements.py): the reduction of
    # an instalment is its fee less that amount, so the total stays as agreed even if the fee is corrected later.
    agreement = FeeAgreement.objects.filter(student=student, year=year, status=FeeAgreement.Status.APPROVED,
                                            basis=FeeAgreement.Basis.AGREED).exclude(split=FeeAgreement.Split.OLDER).first()
    agreed_amounts = {}
    if agreement is not None:
        agreed_amounts = {(line.rate_id, line.instalment_id): line.agreed
                          for line in FeeAgreementLine.objects.filter(agreement=agreement, instalment__isnull=False)}
    targets = {}
    for (rate_id, instalment_id), fee in fee_lines.items():
        rate, off, used = rates[rate_id], ZERO, None
        agreed = agreed_amounts.get((rate_id, instalment_id))
        if agreed is not None and fee - agreed > 0:
            off = fee - agreed
            used = next((c for c in approved if c.agreement_id == agreement.pk and c.head_id == rate.head_id), None)
        for c in approved:
            if c.head_id and c.head_id != rate.head_id:
                continue
            if agreement is not None and c.agreement_id == agreement.pk:
                continue  # worked out above, from the stored amounts
            if c.percent is not None:
                part = (fee * c.percent / 100).quantize(RUPEE, rounding=ROUND_HALF_UP)
            else:
                # A yearly amount is spread over the instalments like the fee itself.
                part = dict((i.pk, a) for i, a in split(c.amount, rate.plan.instalments.all())).get(instalment_id, ZERO)
            off += part
            used = used or c
        targets[(rate_id, instalment_id)] = (-min(max(fee, ZERO), off), used)
    return targets


@transaction.atomic
def apply_concessions(*, user, student, year):
    """Add (or take back) concession entries so they match the approved concessions. Returns entries added."""
    existing = {(r["rate_id"], r["instalment_id"]): r["t"] for r in
                Charge.objects.filter(student=student, year=year, kind=Charge.Kind.CONCESSION)
                .values("rate_id", "instalment_id").annotate(t=Sum("amount")).order_by()}
    fee_lines = _fee_lines(student, year)
    targets = concession_targets(student, year)
    sample = {(c.rate_id, c.instalment_id): c for c in
              Charge.objects.filter(student=student, year=year, kind=Charge.Kind.FEE).select_related("head", "instalment")}
    added = 0
    for key in fee_lines:
        target, concession = targets.get(key, (ZERO, None))
        diff = target - existing.get(key, ZERO)
        if not diff:
            continue
        fee = sample.get(key)
        if fee is None:
            continue
        label = (_("Concession – %(what)s") if diff < 0 else _("Concession taken off – %(what)s")) % {"what": fee.label}
        Charge.objects.create(student=student, year=year, kind=Charge.Kind.CONCESSION, head=fee.head, rate_id=key[0],
                              instalment_id=key[1], label=label, due_date=fee.due_date, amount=diff,
                              concession=concession, reason=concession.reason if concession else "", created_by=user)
        added += 1
    return added


@transaction.atomic
def ask_concession(*, request, student, year, kind, head, percent, amount, reason):
    if kind == Concession.Kind.RTE:
        head, percent, amount = None, Decimal(100), None
    if (percent is None) == (amount is None):
        raise NotAllowed(_("Write either a share (%) or an amount, not both."))
    concession = Concession.objects.create(student=student, year=year, kind=kind, head=head, percent=percent,
                                           amount=amount, reason=reason, asked_by=request.user)
    audit.record("concession_asked", request=request, target=student,
                 changes={"year": year.name, "kind": kind, "what": str(concession.what), "reason": reason[:200]})
    return concession


@transaction.atomic
def decide_concession(*, request, concession, approve, note=""):
    if concession.status != Concession.Status.ASKED:
        raise NotAllowed(_("This concession has already been decided."))
    if not approve and not note.strip():
        raise NotAllowed(_("Please write why it is refused."))
    concession.status = Concession.Status.APPROVED if approve else Concession.Status.REFUSED
    concession.decided_by, concession.decided_at, concession.decision_note = request.user, timezone.now(), note
    concession.save()
    added = apply_concessions(user=request.user, student=concession.student, year=concession.year) if approve else 0
    audit.record("concession_approved" if approve else "concession_refused", request=request, target=concession.student,
                 changes={"concession": concession.pk, "what": str(concession.what), "entries": added, "note": note[:200]})
    return added


@transaction.atomic
def end_concession(*, request, concession, note):
    if concession.status != Concession.Status.APPROVED:
        raise NotAllowed(_("Only an approved concession can be ended."))
    if not note.strip():
        raise NotAllowed(_("Please write why."))
    concession.status, concession.decision_note = Concession.Status.ENDED, note
    concession.save(update_fields=["status", "decision_note", "updated_at"])
    added = apply_concessions(user=request.user, student=concession.student, year=concession.year)
    audit.record("concession_ended", request=request, target=concession.student,
                 changes={"concession": concession.pk, "entries": added, "note": note[:200]})
    return added


# --- Cancelling instalments, and students who leave -------------------------------------------------------------


def cancellable(student, year, after=None):
    """
    Lines not cancelled whose fee (less concession) is more than 0; only those due after `after` if given.
    Cancelling takes off the whole fee of the line: whatever was already paid on it becomes
    "Paid more than owed" (to use for other instalments or to refund).
    """
    out = []
    for line in lines(student, year):
        line["net"] = line["charged"] + line["concession"]
        if line["net"] > 0 and not line["cancelled"] and (after is None or line["due_date"] > after):
            out.append(line)
    return out


@transaction.atomic
def cancel_lines(*, request, student, year, chosen, reason):
    """Cancel the chosen lines: a negative entry for what is still owed on each. Returns the total taken off."""
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    taken = ZERO
    for line in chosen:
        Charge.objects.create(student=student, year=year, kind=Charge.Kind.CANCELLED, rate_id=line["rate_id"],
                              head_id=FeeRate.objects.filter(pk=line["rate_id"]).values_list("head_id", flat=True).first(),
                              instalment_id=line["instalment_id"], fine_for=line["fine_for"],
                              label=_("Cancelled – %(what)s") % {"what": line["label"]}, due_date=line["due_date"],
                              amount=-line["net"], reason=reason, created_by=request.user)
        taken += line["net"]
    audit.record("fee_instalments_cancelled", request=request, target=student,
                 changes={"year": year.name, "lines": len(chosen), "total": str(taken), "reason": reason[:200]})
    return taken


def line_key(line):
    return f"{line['kind']}:{line['rate_id'] or ''}:{line['instalment_id'] or ''}:{line['fine_for'] or ''}"


def leaving_date(student):
    change = student.status_changes.order_by("-changed_at").first()
    return change.effective_date if change else timezone.localdate()


# --- Adding a missed instalment by hand (students who joined during the year) -------------------------------------


def missed_instalments(student, year):
    """Instalments of the student's class fees that were never charged to them."""
    enrolment = student.enrolments.filter(year=year, ended_at__isnull=True).first()
    if enrolment is None:
        return []
    from .models import OptionalFee

    takes = set(OptionalFee.objects.filter(student=student, year=year).values_list("head_id", flat=True))
    charged = set(Charge.objects.filter(student=student, year=year, kind=Charge.Kind.FEE)
                  .values_list("rate_id", "instalment_id"))
    out = []
    for rate in (FeeRate.objects.filter(year=year, school_class=enrolment.school_class)
                 .select_related("head", "plan").prefetch_related("plan__instalments")):
        if rate.head.is_optional and rate.head_id not in takes:
            continue
        for instalment, amount in split(rate.amount, rate.plan.instalments.all()):
            if (rate.pk, instalment.pk) not in charged and amount > 0:
                out.append({"rate": rate, "instalment": instalment, "amount": amount,
                            "key": f"{rate.pk}:{instalment.pk}", "label": f"{rate.head.name} – {instalment.label}"})
    return out


@transaction.atomic
def add_missed(*, request, student, year, chosen, reason):
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    for row in chosen:
        rate, instalment = row["rate"], row["instalment"]
        Charge.objects.create(student=student, year=year, kind=Charge.Kind.FEE, head=rate.head, rate=rate,
                              instalment=instalment, label=row["label"], due_date=instalment.due_date,
                              amount=row["amount"], reason=reason, added_by_hand=True, created_by=request.user)
    apply_concessions(user=request.user, student=student, year=year)
    from .agreements import apply_extras

    apply_extras(user=request.user, student=student, year=year)
    audit.record("fee_instalments_added_by_hand", request=request, target=student, changes={
        "year": year.name, "instalments": [r["label"] for r in chosen], "reason": reason[:200],
        "joined": str(joining_date(student, year) or "")})


# --- Late fines ---------------------------------------------------------------------------------------------------


def late_fine_suggestions(year, today=None):
    """
    Suggested fines: one per student and late due date (owed after the grace days, no fine yet),
    never more than the rule's limit per student for the year. Nothing is saved: a person confirms.
    """
    today = today or timezone.localdate()
    rule = LateFineRule.objects.filter(year=year).first()
    if rule is None:
        return None, []
    from datetime import timedelta

    last_day = today - timedelta(days=rule.grace_days)
    from apps.finance.models import Allocation

    charged = (Charge.objects.filter(year=year, due_date__lt=last_day, rate__isnull=False)
               .values("student_id", "due_date").annotate(t=Sum("amount")).order_by("student_id", "due_date"))
    paid = {(r["charge__student_id"], r["charge__due_date"]): r["t"] for r in
            Allocation.objects.filter(charge__year=year, charge__due_date__lt=last_day, charge__rate__isnull=False)
            .values("charge__student_id", "charge__due_date").annotate(t=Sum("amount")).order_by()}
    owed = [{**r, "t": r["t"] - paid.get((r["student_id"], r["due_date"]), ZERO)} for r in charged]
    owed = [r for r in owed if r["t"] > 0]
    fined = set(Charge.objects.filter(year=year, kind=Charge.Kind.LATE_FINE).values_list("student_id", "fine_for"))
    fines_so_far = {r["student_id"]: r["t"] for r in Charge.objects.filter(year=year, rate__isnull=True)
        .values("student_id").annotate(t=Sum("amount")).order_by()}
    from apps.students.models import Student

    students = {s.pk: s for s in Student.objects.filter(pk__in={r["student_id"] for r in owed}).with_class(year)}
    out = []
    for r in owed:
        if (r["student_id"], r["due_date"]) in fined:
            continue
        room = rule.cap - fines_so_far.get(r["student_id"], ZERO)
        fine = min(rule.amount, room)
        if fine <= 0:
            continue
        fines_so_far[r["student_id"]] = fines_so_far.get(r["student_id"], ZERO) + fine
        out.append({"student": students[r["student_id"]], "due_date": r["due_date"], "owed": r["t"], "fine": fine,
                    "key": f"{r['student_id']}:{r['due_date'].isoformat()}"})
    return rule, out


@transaction.atomic
def confirm_fines(*, request, year, chosen):
    today = timezone.localdate()
    for row in chosen:
        Charge.objects.create(
            student=row["student"], year=year, kind=Charge.Kind.LATE_FINE, fine_for=row["due_date"], due_date=today,
            label=_("Late fine – instalment due %(date)s") % {"date": row["due_date"].strftime("%d-%m-%Y")},
            amount=row["fine"], created_by=request.user)
    audit.record("late_fines_confirmed", request=request, changes={
        "year": year.name, "fines": len(chosen), "total": str(sum((r["fine"] for r in chosen), ZERO))})
