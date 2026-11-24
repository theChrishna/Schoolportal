"""
Fees agreed at admission: a fee for one student and one year that differs from the standard fee of the class.
Every write goes through here (with the activity log). Notes and draft settings: docs/fees-staff-payroll.md, docs/TODO.md.

- The standard and the agreed amount of each kind of fee are both kept (FeeAgreementLine, never changed).
- A lower fee becomes a concession of the kind "Fee agreed at admission" for that kind of fee (the existing concession
  rules then spread it over the instalments, in whole rupees, and keep it when the fee is charged later or corrected).
  A higher fee becomes "Agreed extra" entries, spread the same way.
- Up to the limit (AgreedFeeRule; ₹0 when none is saved) a lower fee takes effect at once. More than that, or any higher
  fee, waits for another person with fees.approve: never the person who agreed it.
- Until it is approved the standard fee is owed (nothing is put on hold), so every list stays right.
- Nothing is edited later: a change is a new agreement that replaces the one in force once it takes effect.
"""

from collections import OrderedDict
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit, same_person

from .models import AgreedFeeRule, Charge, Concession, FeeAgreement, FeeAgreementLine, FeeRate, OptionalFee
from .services import NotAllowed, split

ZERO = Decimal(0)


# --- Settings ------------------------------------------------------------------------------------------------------


def limit_on(day=None):
    """How much less than the standard takes effect at once on `day` (₹0 when no rule is saved: everything waits)."""
    day = day or timezone.localdate()
    rule = AgreedFeeRule.objects.filter(effective_from__lte=day).order_by("-effective_from").first()
    return rule.approve_up_to if rule else ZERO


# --- Working it out (nothing saved) -------------------------------------------------------------------------------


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


def with_agreed(lines, agreed):
    """Adds "agreed" and "difference" to each line; `agreed` is {head id: amount}, missing = the standard."""
    out = []
    for line in lines:
        value = agreed.get(line["head"].pk)
        value = line["standard"] if value is None else value
        out.append({**line, "agreed": value, "difference": value - line["standard"]})
    return out


def totals(lines):
    return {
        "standard": sum((line["standard"] for line in lines), ZERO),
        "agreed": sum((line["agreed"] for line in lines), ZERO),
        "less": sum((-line["difference"] for line in lines if line["difference"] < 0), ZERO),
        "more": sum((line["difference"] for line in lines if line["difference"] > 0), ZERO),
        "differs": any(line["difference"] for line in lines),
    }


def needs_approval(t, limit):
    return t["more"] > 0 or t["less"] > limit


def schedule(lines, joined=None):
    """
    What is owed and by when: one row per instalment (all kinds of fee together), standard and agreed amount.
    The agreed amount is worked out like the ledger does it: the reduction (or extra) of each kind of fee is spread
    over that fee's instalments in whole rupees. Instalments due before `joined` are not charged (mid-year joiner).
    """
    rows = OrderedDict()
    for line in lines:
        instalments = list(line["rate"].plan.instalments.all())
        std = dict((i.pk, a) for i, a in split(line["standard"], instalments))
        less = dict((i.pk, a) for i, a in split(max(-line["difference"], ZERO), instalments))
        more = dict((i.pk, a) for i, a in split(max(line["difference"], ZERO), instalments))
        for i in instalments:
            if joined and i.due_date < joined:
                continue
            row = rows.setdefault((i.due_date, i.label), {"label": i.label, "due_date": i.due_date, "standard": ZERO,
                                                          "agreed": ZERO})
            row["standard"] += std[i.pk]
            row["agreed"] += std[i.pk] - min(less[i.pk], std[i.pk]) + more[i.pk]
    return sorted(rows.values(), key=lambda r: r["due_date"])


def skipped_instalments(lines, joined):
    """Instalments due before the date of admission (not charged to a mid-year joiner)."""
    if not joined:
        return []
    seen = OrderedDict()
    for line in lines:
        for i in line["rate"].plan.instalments.all():
            if i.due_date < joined:
                seen[(i.due_date, i.label)] = i
    return list(seen.values())


# --- Reading -------------------------------------------------------------------------------------------------------


def in_force(student, year):
    return FeeAgreement.objects.filter(student=student, year=year, status=FeeAgreement.Status.APPROVED).first()


def waiting(student, year):
    return FeeAgreement.objects.filter(student=student, year=year, status=FeeAgreement.Status.WAITING).first()


def waiting_count(year=None):
    qs = FeeAgreement.objects.filter(status=FeeAgreement.Status.WAITING)
    return qs.filter(year=year).count() if year else qs.count()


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


@transaction.atomic
def record(*, request, student, year, lines, reason_kind, reason, replaces=None):
    """
    Save an agreed fee. `lines` come from standard_lines() + with_agreed(); the standard is always taken again from
    the fee setup. Within the limit it takes effect at once; otherwise it waits. Returns the agreement.
    """
    from apps.students.models import Student

    Student.objects.select_for_update().filter(pk=student.pk).first()  # one agreement of a student at a time
    if year.is_closed:
        raise NotAllowed(_("%(year)s is closed.") % {"year": year.name})
    lines = [{**line, "standard": line["rate"].amount, "difference": line["agreed"] - line["rate"].amount} for line in lines]
    if any(line["agreed"] < 0 for line in lines):
        raise NotAllowed(_("An agreed fee cannot be less than ₹0."))
    t = totals(lines)
    if not t["differs"] and replaces is None:
        raise NotAllowed(_("The agreed fee is the same as the standard fee, so there is nothing to record."))
    if t["differs"] and (reason_kind not in FeeAgreement.Reason.values or not reason.strip()):
        raise NotAllowed(_("Please choose why and write a few words about it."))
    if waiting(student, year):
        raise NotAllowed(_("An agreed fee for this student is already waiting for approval. It must be decided first."))
    if replaces is not None and replaces.status != FeeAgreement.Status.APPROVED:
        raise NotAllowed(_("Only the agreed fee in force can be changed."))
    limit = limit_on()
    agreement = FeeAgreement.objects.create(
        student=student, year=year, reason_kind=reason_kind or FeeAgreement.Reason.OTHER,
        reason=reason.strip() or _("Back to the standard fee"), total_standard=t["standard"], total_agreed=t["agreed"],
        less=t["less"], more=t["more"], limit=limit, needs_approval=needs_approval(t, limit), agreed_by=request.user,
        replaces=replaces)
    for line in lines:
        FeeAgreementLine.objects.create(agreement=agreement, rate=line["rate"], head=line["head"], standard=line["standard"],
                                        agreed=line["agreed"])
    audit.record("fee_agreed", request=request, target=student, changes={
        "agreement": agreement.pk, "year": year.name, "standard": str(t["standard"]), "agreed": str(t["agreed"]),
        "less": str(t["less"]), "more": str(t["more"]), "limit": str(limit), "needs_approval": agreement.needs_approval,
        "reason": f"{reason_kind}: {reason[:200]}", "replaces": replaces.pk if replaces else None})
    if not agreement.needs_approval:
        _put_in_force(agreement, request.user, auto=True)
        audit.record("fee_agreement_approved", request=request, target=student, changes={
            "agreement": agreement.pk, "at_once": True, "limit": str(limit)})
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
    for line in agreement.lines.select_related("head"):
        if line.agreed < line.standard:
            Concession.objects.create(
                student=agreement.student, year=agreement.year, kind=Concession.Kind.AGREED, head=line.head,
                amount=line.standard - line.agreed, reason=why, status=Concession.Status.APPROVED,
                asked_by=agreement.agreed_by, asked_at=agreement.agreed_at, decided_by=user, decided_at=now,
                decision_note=_("Within the limit: took effect at once") if auto else "", agreement=agreement)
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
    if agreement is None or agreement.more <= 0:
        return {}
    extra = {line.head_id: line.agreed - line.standard for line in agreement.lines.all() if line.agreed > line.standard}
    keys = _fee_lines(student, year)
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


def plans_text(lines):
    """'Two instalments (15-07-2026, 15-01-2027)' for the plans used by these fees."""
    seen = OrderedDict()
    for line in lines:
        plan = line["rate"].plan
        seen.setdefault(plan.pk, f"{plan.name} ({', '.join(i.due_date.strftime('%d-%m-%Y') for i in plan.instalments.all())})")
    return "; ".join(seen.values())


def fee_part(form):
    """Template context for templates/fees/_admission_fees.html from an AgreedFeeForm."""
    lines = [{**line, "agreed_name": f"agreed_{line['head'].pk}"} for line in form.lines()]
    return {"fees": form, "fee_year": form.year, "fee_class": form.school_class, "fee_lines": lines,
            "fee_totals": totals(lines), "fee_plans": plans_text(lines),
            "reason_fields": [n for n in ("reason_kind", "reason") if n in form.fields]}


def check_context(*, lines, year, joined, how=None, user=None):
    """What the check page shows: amounts, difference, who decides, what is owed and when."""
    from apps.academics.models import Enrolment

    t = totals(lines)
    limit = limit_on()
    waits = needs_approval(t, limit)
    notes = []
    if how == Enrolment.How.TRANSFERRED_IN and not joined:
        notes.append(_("“Transferred in mid-year”, but the date of admission is not after the first day of %(year)s, "
                       "so the whole year is charged. Check the date of admission.") % {"year": year.name})
    skipped = skipped_instalments(lines, joined)
    if skipped:
        notes.append(_("Joined on %(d)s: instalments due before that day are not charged.") % {"d": joined.strftime("%d-%m-%Y")})
    if waits:
        who = _("A higher fee always waits for approval.") if t["more"] else _(
            "More than %(limit)s less, so it waits for approval.") % {"limit": _inr(limit)}
        decision = [who, _("The head or the chairman decides it, but not the person who agreed it. "
                           "Until then the standard fee is owed.")]
    else:
        decision = [_("Within the limit of %(limit)s less: it takes effect at once.") % {"limit": _inr(limit)}]
    return {"check_lines": lines, "check_totals": t, "check_decision": decision, "check_waits": waits,
            "check_schedule": schedule(lines, joined), "check_notes": notes, "check_year": year}


def _inr(value):
    from apps.core.templatetags.display import inr

    return inr(value)
