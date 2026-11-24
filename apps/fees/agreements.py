"""
Fees agreed at admission: one total fee for a student for a year, which may be lower or higher than the fee structure.
Every write goes through here (with the activity log). Notes and draft settings: docs/fees-staff-payroll.md, docs/TODO.md.

- At admission staff type ONE number, the total payable for the year, or leave the tick "Same as the fee structure".
  Both are saved (FeeAgreement.basis), so reports can tell a negotiated amount from the fee structure.
- The portal splits an agreed total over every instalment the student is charged, of every kind of fee, in the same
  proportions as the standard fee, in whole rupees, with the remainder on the last instalment (split_total). Staff may
  instead choose the amount of each kind of fee (split_by_kind; it must add up to the total). The amount of every
  instalment is stored (FeeAgreementLine, never changed) and the ledger charges exactly that: the check page, the Fees
  tab and the receipts never differ by a rupee.
- Ledger: where the agreed amount of an instalment is lower than its fee, a concession of kind "Fee agreed at admission"
  takes off the difference; where it is higher, "Agreed extra" entries add it (apps/fees/accounts.py concession_targets,
  extra_targets here). A negotiated total stays fixed if the fee structure is corrected later; "same as the fee
  structure" follows the correction.
- Approval is judged on the total: up to the limit less (AgreedFeeRule.approve_up_to) or the limit more (higher_up_to,
  ₹0 = a higher total always waits) it takes effect at once; beyond that another person with fees.approve decides,
  never the person who agreed it. Until then the fee in force (the fee structure) is owed.
- Nothing is edited later: "Change the agreed total" is a new agreement that replaces the one in force once it takes
  effect. Only the difference is entered, spread over the instalments not yet paid in full (spread_change).
- Agreements made before the single total (split "older") keep one line per kind of fee and the old rule.
"""

from collections import OrderedDict
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit, same_person

from .models import AgreedFeeRule, Charge, Concession, FeeAgreement, FeeAgreementLine, FeeRate, OptionalFee
from .services import RUPEE, NotAllowed, split

ZERO = Decimal(0)
STRUCTURE, AGREED = FeeAgreement.Basis.STRUCTURE, FeeAgreement.Basis.AGREED


# --- Settings ------------------------------------------------------------------------------------------------------


def limits_on(day=None):
    """(less, more): how far below / above the standard total takes effect at once on `day` (₹0 each when no rule)."""
    day = day or timezone.localdate()
    rule = AgreedFeeRule.objects.filter(effective_from__lte=day).order_by("-effective_from").first()
    return (rule.approve_up_to, rule.higher_up_to) if rule else (ZERO, ZERO)


def limit_on(day=None):
    return limits_on(day)[0]


def needs_approval(standard, agreed, limits):
    limit, higher = limits
    return standard - agreed > limit or agreed - standard > higher


# --- The fee structure of a student ---------------------------------------------------------------------------------


def standard_lines(year, school_class, takes=()):
    """[{"rate", "head", "standard"}]: the class's fees for the year; optional fees only if the student takes them."""
    if year is None or school_class is None:
        return []
    takes = set(takes)
    rates = (FeeRate.objects.filter(year=year, school_class=school_class, head__is_active=True)
             .select_related("head", "plan").prefetch_related("plan__instalments").order_by("head__position", "head__name"))
    return [{"rate": r, "head": r.head, "standard": r.amount} for r in rates
            if not r.head.is_optional or r.head_id in takes]


def optional_heads(year, school_class):
    """Optional fees (transport, hostel) that the class has a fee for this year."""
    if year is None or school_class is None:
        return []
    return [r.head for r in FeeRate.objects.filter(year=year, school_class=school_class, head__who_pays="optional",
                                                   head__is_active=True).select_related("head").order_by("head__position")]


def cells(year, school_class, takes=(), joined=None):
    """
    [{"rate", "head", "instalment", "standard"}]: every instalment of every kind of fee the student is charged, with
    its standard amount: the same whole-rupee amounts the fee setup charges (services.plan_charges). Instalments due
    before a mid-year joiner's date of admission are left out. In the order the split uses: due date, then kind of fee.
    """
    out = []
    for line in standard_lines(year, school_class, takes):
        for instalment, amount in split(line["standard"], line["rate"].plan.instalments.all()):
            if (joined and instalment.due_date < joined) or amount <= 0:
                continue
            out.append({"rate": line["rate"], "head": line["head"], "instalment": instalment, "standard": amount})
    out.sort(key=lambda c: (c["instalment"].due_date, c["head"].position, c["head"].name, c["instalment"].pk))
    return out


def skipped_instalments(year, school_class, takes=(), joined=None):
    """Instalments due before the date of admission (not charged to a mid-year joiner)."""
    if not joined:
        return []
    seen = OrderedDict()
    for line in standard_lines(year, school_class, takes):
        for i in line["rate"].plan.instalments.all():
            if i.due_date < joined:
                seen[(i.due_date, i.label)] = i
    return list(seen.values())


def total_of(rows, key="standard"):
    return sum((r[key] for r in rows), ZERO)


def by_head(rows):
    """[{"head", "standard", "agreed"}] per kind of fee, in the order the kinds first appear."""
    out = OrderedDict()
    for r in rows:
        h = out.setdefault(r["head"].pk, {"head": r["head"], "standard": ZERO, "agreed": ZERO})
        h["standard"] += r["standard"]
        h["agreed"] += r.get("agreed", r["standard"])
    return list(out.values())


# --- The split (nothing saved) ----------------------------------------------------------------------------------------


def share(total, weights):
    """
    `total` split in proportion to `weights`, in whole rupees, the remainder on the last part, no part below ₹0.
    (Rounding to the nearest rupee; if that would leave the last part below ₹0, every other part is rounded down.)
    """
    weights = list(weights)
    if not weights:
        return []
    if total < 0:
        return [-p for p in share(-total, weights)]
    whole = sum(weights, ZERO)
    if whole <= 0:
        return [ZERO] * (len(weights) - 1) + [total]
    for rounding in (ROUND_HALF_UP, ROUND_FLOOR):
        parts = [(total * w / whole).quantize(RUPEE, rounding=rounding) for w in weights[:-1]]
        last = total - sum(parts, ZERO)
        if last >= 0:
            return parts + [last]
    raise AssertionError("unreachable")  # rounded down, the other parts never add up to more than the total


def split_total(rows, total):
    """The agreed total over every charged instalment, in proportion to the standard amounts."""
    return [{**r, "agreed": a} for r, a in zip(rows, share(total, [r["standard"] for r in rows]))]


def split_by_kind(rows, amounts):
    """`amounts` {head id: agreed amount for the charged part of the year}, each spread over that fee's instalments."""
    out = [dict(r) for r in rows]
    for head_id in OrderedDict.fromkeys(r["head"].pk for r in rows):
        mine = [r for r in out if r["head"].pk == head_id]
        for r, a in zip(mine, share(amounts.get(head_id, ZERO), [r["standard"] for r in mine])):
            r["agreed"] = a
    return out


def key(row):
    return (row["rate"].pk, row["instalment"].pk)


def spread_change(base, total, closed=()):
    """
    A change of the agreed total: the difference goes on the instalments not yet paid in full (`closed` = keys of those
    paid in full), in proportion to their standard amounts, remainder on the last; if all are paid, on the last one.
    If that would take an instalment below ₹0, the whole total is split again over every instalment.
    """
    diff = total - total_of(base, "agreed")
    out = [dict(r) for r in base]
    open_rows = [r for r in out if key(r) not in closed] or out[-1:]
    for r, part in zip(open_rows, share(diff, [r["standard"] for r in open_rows])):
        r["agreed"] += part
    if any(r["agreed"] < 0 for r in out):
        return split_total(base, total)
    return out


def current_amounts(agreement, rows):
    """What each charged instalment costs under the agreement in force (the fee structure when there is none)."""
    if agreement is None or agreement.at_structure:
        return [{**r, "agreed": r["standard"]} for r in rows]
    if agreement.by_instalment:
        stored = {(line.rate_id, line.instalment_id): line.agreed for line in agreement.lines.all()}
        return [{**r, "agreed": stored.get(key(r), r["standard"])} for r in rows]
    return split_total(rows, agreement.total_agreed)  # an older agreement: its total, split as now


def plan(*, year, school_class, takes=(), joined=None, basis, total=None, by_kind=None, current=None, closed=()):
    """
    What would be saved (nothing is saved): {"basis", "split", "standard", "agreed", "rows" (every charged instalment
    with "standard" and "agreed"), "skipped"}. A total equal to the fee structure, not split by hand, is the fee
    structure. `current`: the agreement in force, for a change (only the difference is spread, see spread_change).
    """
    rows = cells(year, school_class, takes, joined)
    standard = total_of(rows)
    how = FeeAgreement.Split.AUTO
    if basis == AGREED and by_kind is None and total == standard:
        basis = STRUCTURE
    if basis == STRUCTURE:
        rows = [{**r, "agreed": r["standard"]} for r in rows]
    elif by_kind is not None:
        rows, how = split_by_kind(rows, by_kind), FeeAgreement.Split.BY_KIND
    elif current is not None:
        rows = spread_change(current_amounts(current, rows), total, closed)
    else:
        rows = split_total(rows, total)
    return {"basis": basis, "split": how, "standard": standard, "agreed": total_of(rows, "agreed"), "rows": rows,
            "skipped": skipped_instalments(year, school_class, takes, joined)}


def split_table(rows):
    """For the check page: {"heads", "rows" (one per instalment: label, due date, amounts per kind, totals), "totals"}."""
    heads = list(OrderedDict((r["head"].pk, r["head"]) for r in rows).values())
    table = OrderedDict()
    for r in rows:
        i = r.get("instalment")
        k = (i.due_date, i.label) if i else (None, "")
        t = table.setdefault(k, {"label": i.label if i else _("For the year"), "due_date": i.due_date if i else None,
                                 "amounts": OrderedDict((h.pk, None) for h in heads), "standard": ZERO, "agreed": ZERO})
        t["amounts"][r["head"].pk] = r["agreed"]
        t["standard"] += r["standard"]
        t["agreed"] += r["agreed"]
    out = [{**t, "amounts": list(t["amounts"].values())} for t in table.values()]
    per_head = by_head(rows)
    return {"heads": heads, "rows": out, "per_head": per_head}


# --- Reading -------------------------------------------------------------------------------------------------------


def in_force(student, year):
    return FeeAgreement.objects.filter(student=student, year=year, status=FeeAgreement.Status.APPROVED).first()


def waiting(student, year):
    return FeeAgreement.objects.filter(student=student, year=year, status=FeeAgreement.Status.WAITING).first()


def waiting_count(year=None):
    qs = FeeAgreement.objects.filter(status=FeeAgreement.Status.WAITING)
    return qs.filter(year=year).count() if year else qs.count()


def balance_if_approved(student, year, agreement, balance):
    """The balance once a waiting total takes effect: today's balance, moved by the change of the total."""
    current = in_force(student, year)
    before = current.total_agreed if current is not None and not current.at_structure else agreement.total_standard
    return balance + agreement.total_agreed - before


def own_agreement(user, agreement):
    """Different-person rule (apps/core/same_person.py AGREED_FEE): this person agreed the fee."""
    return agreement.agreed_by_id == user.pk


def decision_refusal(user, agreement, on_purpose=False):
    """Why this person cannot approve or refuse this agreed fee, or None. `on_purpose`: see apps/core/same_person.py."""
    if agreement.status != FeeAgreement.Status.WAITING:
        return _("This agreed fee is no longer waiting for approval (%(s)s).") % {"s": agreement.get_status_display()}
    if own_agreement(user, agreement):
        refusal = same_person.refusal(user, _(
            "You agreed this fee yourself. Another person who approves fees (the head or the chairman) must decide it."),
            on_purpose=on_purpose)
        if refusal:
            return refusal
    if agreement.year.is_closed:
        return _("%(year)s is closed.") % {"year": agreement.year.name}
    return None


# --- Writing -------------------------------------------------------------------------------------------------------


def student_setup(student, year):
    """(class, optional fees taken, date joined) of a student in a year, from their class and fee records."""
    from .services import joining_date

    enrolment = student.enrolments.filter(year=year, ended_at__isnull=True).select_related("school_class").first()
    takes = set(OptionalFee.objects.filter(student=student, year=year).values_list("head_id", flat=True))
    return (enrolment.school_class if enrolment else None), takes, joining_date(student, year)


def paid_in_full(student, year):
    """Keys (rate id, instalment id) of the student's instalments with nothing left to pay (paid, or cancelled)."""
    from .accounts import lines

    return {(line["rate_id"], line["instalment_id"]) for line in lines(student, year)
            if line["kind"] == "fee" and line["owed"] <= 0}


def plan_for(student, year, *, basis, total=None, by_kind=None, current=None):
    """plan() for an existing student (a change on the Fees tab, or the admission once the student is saved)."""
    school_class, takes, joined = student_setup(student, year)
    if school_class is None:
        raise NotAllowed(_("The student has no class in %(year)s.") % {"year": year.name})
    return plan(year=year, school_class=school_class, takes=takes, joined=joined, basis=basis, total=total,
                by_kind=by_kind, current=current, closed=paid_in_full(student, year) if current is not None else ())


@transaction.atomic
def record(*, request, student, year, basis, total=None, by_kind=None, reason_kind="", reason="", replaces=None):
    """
    Save the fee of a student for a year: the fee structure, or an agreed total (split by the portal, or by kind of fee
    when `by_kind` is given). The amounts are always worked out again from the fee setup here. Within the limits it
    takes effect at once; otherwise it waits. Returns the agreement (None when the class has no fee yet).
    """
    from apps.students.models import Student

    Student.objects.select_for_update().filter(pk=student.pk).first()  # one agreement of a student at a time
    if year.is_closed:
        raise NotAllowed(_("%(year)s is closed.") % {"year": year.name})
    if waiting(student, year):
        raise NotAllowed(_("An agreed fee for this student is already waiting for approval. It must be decided first."))
    if replaces is not None and replaces.status != FeeAgreement.Status.APPROVED:
        raise NotAllowed(_("Only the agreed fee in force can be changed."))
    if basis == AGREED:
        if total is None or total < 0:
            raise NotAllowed(_("Type the total fee agreed for this student (₹0 or more)."))
        if by_kind is not None:
            if any(v is None or v < 0 for v in by_kind.values()):
                raise NotAllowed(_("Each kind of fee needs an amount of ₹0 or more."))
            if sum(by_kind.values(), ZERO) != total:
                raise NotAllowed(_("The amounts by kind of fee add up to %(sum)s. They must add up to the agreed total, "
                                   "%(total)s.") % {"sum": _inr(sum(by_kind.values(), ZERO)), "total": _inr(total)})
    p = plan_for(student, year, basis=basis, total=total, by_kind=by_kind, current=replaces)
    if not p["rows"]:
        if p["basis"] == AGREED:
            raise NotAllowed(_("There is no fee for the class in %(year)s yet, so no total can be agreed.") % {"year": year.name})
        return None
    differs = p["agreed"] != p["standard"]
    if differs and (reason_kind not in FeeAgreement.Reason.values or not reason.strip()):
        raise NotAllowed(_("Please choose why and write a few words about it."))
    limits = limits_on()
    waits = p["basis"] == AGREED and needs_approval(p["standard"], p["agreed"], limits)
    agreement = FeeAgreement.objects.create(
        student=student, year=year, basis=p["basis"], split=p["split"],
        reason_kind=reason_kind if differs else "", reason=reason.strip() if differs else "",
        total_standard=p["standard"], total_agreed=p["agreed"], less=max(p["standard"] - p["agreed"], ZERO),
        more=max(p["agreed"] - p["standard"], ZERO), limit=limits[0], higher_limit=limits[1], needs_approval=waits,
        agreed_by=request.user, replaces=replaces)
    if p["basis"] == AGREED:
        for r in p["rows"]:
            FeeAgreementLine.objects.create(agreement=agreement, rate=r["rate"], head=r["head"], instalment=r["instalment"],
                                            standard=r["standard"], agreed=r["agreed"])
    audit.record("fee_agreed", request=request, target=student, changes={
        "agreement": agreement.pk, "year": year.name, "basis": agreement.basis, "split": agreement.split,
        "standard": str(p["standard"]), "agreed": str(p["agreed"]), "limit": str(limits[0]),
        "higher_limit": str(limits[1]), "needs_approval": waits,
        "reason": f"{reason_kind}: {reason[:200]}" if differs else "", "replaces": replaces.pk if replaces else None})
    if not waits:
        _put_in_force(agreement, request.user, auto=True)
        if agreement.basis == AGREED:
            audit.record("fee_agreement_approved", request=request, target=student, changes={
                "agreement": agreement.pk, "at_once": True, "limit": str(limits[0]), "higher_limit": str(limits[1])})
    return agreement


def _put_in_force(agreement, user, auto):
    """The agreement takes effect: the old one is replaced, its reductions end, the new ones and the extras are entered."""
    from .accounts import apply_concessions

    now = timezone.now()
    old = agreement.replaces
    if old is not None:
        old = FeeAgreement.objects.select_for_update().get(pk=old.pk)
        old.status = FeeAgreement.Status.REPLACED
        old.save(update_fields=["status", "updated_at"])
        for c in old.concessions.filter(status=Concession.Status.APPROVED):
            c.status, c.decision_note = Concession.Status.ENDED, _("Replaced by a newer agreed fee")
            c.save(update_fields=["status", "decision_note", "updated_at"])
    agreement.status, agreement.decided_by, agreement.decided_at = FeeAgreement.Status.APPROVED, user, now
    agreement.save()
    why = f"{agreement.get_reason_kind_display()}: {agreement.reason}"
    # One concession per kind of fee with a reduction: what the reports count. The amount of each instalment comes
    # from the stored lines (accounts.concession_targets).
    less = OrderedDict()
    for line in agreement.lines.select_related("head"):
        if line.agreed < line.standard:
            less.setdefault(line.head_id, [line.head, ZERO])[1] += line.standard - line.agreed
    for head, amount in less.values():
        Concession.objects.create(
            student=agreement.student, year=agreement.year, kind=Concession.Kind.AGREED, head=head, amount=amount,
            reason=why, status=Concession.Status.APPROVED, asked_by=agreement.agreed_by, asked_at=agreement.agreed_at,
            decided_by=user, decided_at=now, decision_note=_("Within the limit: took effect at once") if auto else "",
            agreement=agreement)
    apply_concessions(user=user, student=agreement.student, year=agreement.year)
    apply_extras(user=user, student=agreement.student, year=agreement.year)


@transaction.atomic
def approve(*, request, agreement, on_purpose=False):
    agreement = FeeAgreement.objects.select_for_update().select_related("year", "student").get(pk=agreement.pk)
    refusal = decision_refusal(request.user, agreement, on_purpose)
    if refusal:
        raise NotAllowed(refusal)
    _put_in_force(agreement, request.user, auto=False)
    audit.record("fee_agreement_approved", request=request, target=agreement.student, changes={
        "agreement": agreement.pk, "at_once": False, "agreed": str(agreement.total_agreed)})
    if own_agreement(request.user, agreement):
        same_person.record(request, same_person.AGREED_FEE, agreement.student, agreement=agreement.pk, decision="approved")
    return agreement


@transaction.atomic
def refuse(*, request, agreement, note, on_purpose=False):
    agreement = FeeAgreement.objects.select_for_update().select_related("year", "student").get(pk=agreement.pk)
    refusal = decision_refusal(request.user, agreement, on_purpose)
    if refusal:
        raise NotAllowed(refusal)
    if not note.strip():
        raise NotAllowed(_("Please write why it is refused."))
    agreement.status, agreement.decided_by, agreement.decided_at = FeeAgreement.Status.REFUSED, request.user, timezone.now()
    agreement.decision_note = note.strip()
    agreement.save()
    audit.record("fee_agreement_refused", request=request, target=agreement.student, changes={
        "agreement": agreement.pk, "note": note[:200]})
    if own_agreement(request.user, agreement):
        same_person.record(request, same_person.AGREED_FEE, agreement.student, agreement=agreement.pk, decision="refused")


# --- Agreed extra entries -------------------------------------------------------------------------------------------


def extra_targets(student, year):
    """{(rate id, instalment id): extra} from the agreed fee in force, for the student's charged (not cancelled) lines."""
    from .accounts import _fee_lines

    agreement = in_force(student, year)
    if agreement is None or agreement.basis != AGREED:
        return {}
    keys = _fee_lines(student, year)
    if agreement.by_instalment:
        # The agreed amount of an instalment above its fee: the rest is added (the fee may have been corrected since).
        stored = {(line.rate_id, line.instalment_id): line.agreed for line in agreement.lines.all()}
        return {k: max(stored[k] - fee, ZERO) for k, fee in keys.items() if k in stored}
    if agreement.more <= 0:
        return {}
    extra = {line.head_id: line.agreed - line.standard for line in agreement.lines.all() if line.agreed > line.standard}
    rates = {r.pk: r for r in FeeRate.objects.filter(pk__in={k[0] for k in keys}).prefetch_related("plan__instalments")}
    out = {}
    for rate_id, instalment_id in keys:
        rate = rates[rate_id]
        if rate.head_id in extra:
            out[(rate_id, instalment_id)] = dict((i.pk, a) for i, a in split(extra[rate.head_id], rate.plan.instalments.all())).get(
                instalment_id, ZERO)
    return out


@transaction.atomic
def apply_extras(*, user, student, year):
    """Add (or take back) "Agreed extra" entries so they match the agreed fee in force. Returns entries added."""
    from .accounts import _fee_lines

    existing = {(r["rate_id"], r["instalment_id"]): r["t"] for r in
                Charge.objects.filter(student=student, year=year, kind=Charge.Kind.AGREED_EXTRA)
                .values("rate_id", "instalment_id").annotate(t=Sum("amount")).order_by()}
    targets = extra_targets(student, year)
    if not targets and not existing:
        return 0
    agreement = in_force(student, year)
    sample = {(c.rate_id, c.instalment_id): c for c in
              Charge.objects.filter(student=student, year=year, kind=Charge.Kind.FEE).select_related("head")}
    added = 0
    for key in _fee_lines(student, year):
        diff = targets.get(key, ZERO) - existing.get(key, ZERO)
        fee = sample.get(key)
        if not diff or fee is None:
            continue
        label = (_("Agreed extra – %(what)s") if diff > 0 else _("Agreed extra taken off – %(what)s")) % {"what": fee.label}
        Charge.objects.create(student=student, year=year, kind=Charge.Kind.AGREED_EXTRA, head=fee.head, rate_id=key[0],
                              instalment_id=key[1], label=label, due_date=fee.due_date, amount=diff, agreement=agreement,
                              reason=agreement.reason if agreement else "", created_by=user)
        added += 1
    return added


# --- Admission: optional fees the student takes ---------------------------------------------------------------------


def set_optional_fees(*, user, student, year, heads):
    for head in heads:
        OptionalFee.objects.get_or_create(student=student, year=year, head=head, defaults={"added_by": user})


# --- For the pages ---------------------------------------------------------------------------------------------------


def plans_text(rows):
    """'Two instalments (15-07-2026, 15-01-2027)' for the plans used by these fees."""
    seen = OrderedDict()
    for row in rows:
        plan_ = row["rate"].plan
        seen.setdefault(plan_.pk, f"{plan_.name} ({', '.join(i.due_date.strftime('%d-%m-%Y') for i in plan_.instalments.all())})")
    return "; ".join(seen.values())


def fee_part(form):
    """Template context for templates/fees/_admission_fees.html from an AgreedTotalForm."""
    heads = [{**h, "field": f"by_{h['head'].pk}"} for h in by_head(form.rows)]
    return {"fees": form, "fee_year": form.year, "fee_class": form.school_class, "fee_rows": form.rows,
            "fee_heads": heads, "fee_standard": form.standard_total, "fee_plans": plans_text(form.rows),
            "fee_joined": form.joined, "fee_skipped": skipped_instalments(form.year, form.school_class, form.takes, form.joined),
            "reason_fields": [n for n in ("reason_kind", "reason") if n in form.fields]}


def stored_plan(agreement):
    """plan()-like view of a saved agreement (the decide page): the stored amounts."""
    rows = [{"rate": line.rate, "head": line.head, "instalment": line.instalment, "standard": line.standard,
             "agreed": line.agreed} for line in agreement.lines.select_related("head", "rate__plan", "instalment")]
    return {"basis": agreement.basis, "split": agreement.split, "standard": agreement.total_standard,
            "agreed": agreement.total_agreed, "rows": rows, "skipped": []}


def check_context(*, plan, year, how=None, joined=None, limits=None):
    """What the check page shows: the choice, the totals, who decides, and the split by instalment."""
    from apps.academics.models import Enrolment

    limits = limits or limits_on()
    limit, higher = limits
    standard, agreed = plan["standard"], plan["agreed"]
    waits = plan["basis"] == AGREED and needs_approval(standard, agreed, limits)
    notes = []
    if how == Enrolment.How.TRANSFERRED_IN and not joined:
        notes.append(_("“Transferred in mid-year”, but the date of admission is not after the first day of %(year)s, "
                       "so the whole year is charged. Check the date of admission.") % {"year": year.name})
    if plan["skipped"] and joined:
        notes.append(_("Joined on %(d)s: instalments due before that day are not charged.") % {"d": joined.strftime("%d-%m-%Y")})
    if plan["basis"] == STRUCTURE:
        decision = [_("Same as the fee structure: nothing needs approval.")]
    elif waits:
        if agreed > standard:
            who = _("A higher total always waits for approval.") if not higher else _(
                "More than %(limit)s more, so it waits for approval.") % {"limit": _inr(higher)}
        else:
            who = _("More than %(limit)s less, so it waits for approval.") % {"limit": _inr(limit)}
        decision = [who, _("The head or the chairman decides it, but not the person who agreed it. "
                           "Until then the fee structure is owed.")]
    elif agreed > standard:
        decision = [_("Within the limit of %(limit)s more: it takes effect at once.") % {"limit": _inr(higher)}]
    else:
        decision = [_("Within the limit of %(limit)s less: it takes effect at once.") % {"limit": _inr(limit)}]
    choice = (_("Same as the fee structure") if plan["basis"] == STRUCTURE else
              _("Agreed amount, chosen by kind of fee") if plan["split"] == FeeAgreement.Split.BY_KIND else
              _("Agreed amount, split by the portal in the same proportions as the fee structure"))
    return {"check_plan": plan, "check_choice": choice, "check_standard": standard, "check_agreed": agreed,
            "check_difference": agreed - standard, "check_decision": decision, "check_waits": waits,
            "check_notes": notes, "check_year": year, "check_table": split_table(plan["rows"])}


def _inr(value):
    from apps.core.templatetags.display import inr

    return inr(value)
