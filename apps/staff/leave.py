"""
Leave: kinds of leave, the leave year, balances, adding, approving, refusing and cancelling leave.
Every write goes through here (with the activity log). Defaults and open questions: docs/staff.md.

- Balances are LeaveEntry rows that are only ever added; a balance is their sum.
- Only working days count as leave days: holidays and weekly days off inside a leave are not counted.
- Leave is added (HR, head, chairman) and then approved or refused (head, chairman). Nobody decides their own
  leave. When the approver's login is not linked to a staff record, the portal cannot check that, so the
  approver must confirm it is not their own leave (and this is kept on the leave).
- An approved leave marks attendance "On leave" (half a day: "Half day") for its working days.
- Only leave in the current leave year can be added. A leave that has started cannot be cancelled.
"""

import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from apps.core import audit, same_person

from . import attendance, calendar
from .models import (AttendanceChange, AttendanceStatus, Holiday, JobKind, Leave, LeaveEntry, LeaveType, LeaveYear,
                     StaffAttendance, StaffMember, StaffStatus)

ZERO = Decimal(0)
HALF = Decimal("0.5")

# The usual kinds of leave (docs/staff.md, open question 3). "Add the usual kinds of leave" copies them into the
# institute's own table, where they can be changed. Maternity leave: the CA or a lawyer must confirm the rules.
USUAL_KINDS = [
    {"code": "CL", "name": gettext_noop("Casual leave"), "days_per_year": Decimal(12), "carry_forward_max": None, "half_days": True},
    {"code": "EL", "name": gettext_noop("Earned leave"), "days_per_year": Decimal(15), "carry_forward_max": Decimal(45),
     "half_days": False, "permanent_only": True},
    {"code": "ML", "name": gettext_noop("Medical leave"), "days_per_year": Decimal(10), "carry_forward_max": Decimal(30),
     "half_days": False, "certificate_after": 3},
    # Not a yearly balance: at most 182 days for one leave.
    {"code": "MAT", "name": gettext_noop("Maternity leave"), "days_per_year": None, "max_per_leave": Decimal(182),
     "carry_forward_max": None, "half_days": False},
    {"code": "LWP", "name": gettext_noop("Leave without pay"), "days_per_year": None, "carry_forward_max": None, "half_days": True,
     "paid": False},
]


class NotAllowed(Exception):
    pass


def days_text(value):
    """Decimal days as people write them: 2, 1.5."""
    value = Decimal(value or 0)
    return str(value.quantize(Decimal(1))) if value == value.to_integral() else str(value.normalize())


# --- Kinds of leave and the leave year ---------------------------------------------------------------------------


@transaction.atomic
def add_usual_kinds(*, request):
    added = []
    for kind in USUAL_KINDS:
        if not LeaveType.objects.filter(code__iexact=kind["code"]).exists():
            added.append(LeaveType.objects.create(**{**kind, "name": _(kind["name"])}).code)
    audit.record("leave_kinds_added", request=request, changes={"codes": added})
    return added


def current_year():
    return LeaveYear.objects.filter(is_current=True).first()


def year_end(start):
    """The day before the same date a year later."""
    try:
        nxt = start.replace(year=start.year + 1)
    except ValueError:  # 29 February
        nxt = start.replace(year=start.year + 1, day=28) + datetime.timedelta(days=1)
    return nxt - datetime.timedelta(days=1)


@transaction.atomic
def set_up_first_year(*, request, start):
    if LeaveYear.objects.exists():
        raise NotAllowed(_("The leave year is already set up."))
    year = LeaveYear.objects.create(start_date=start, end_date=year_end(start), is_current=True, started_by=request.user)
    audit.record("leave_year_set_up", request=request, target=year, changes={"from": str(year.start_date), "to": str(year.end_date)})
    return year


def entitled(staff, leave_type):
    return not leave_type.permanent_only or staff.job_kind == JobKind.PERMANENT


def joining_share(leave_type, joining_date, year):
    """
    Days for someone who joins during the leave year: the whole months left (the joining month counts only when
    they join on its 1st), as a share of the year, rounded to half days.
    """
    if not leave_type.limited:
        return ZERO
    first_month = joining_date if joining_date.day == 1 else (joining_date.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    months = (year.end_date.year - first_month.year) * 12 + year.end_date.month - first_month.month + 1
    months = max(0, min(12, months))
    share = Decimal(leave_type.days_per_year) * months / 12
    return (share * 2).quantize(Decimal(1), rounding=ROUND_HALF_UP) / 2


def give_joining_share(*, staff, actor):
    """Called when a staff member is added or joins again during the current leave year."""
    year = current_year()
    if year is None or not (year.start_date < staff.joining_date <= year.end_date):
        return
    for leave_type in LeaveType.objects.filter(is_active=True, days_per_year__isnull=False):
        days = joining_share(leave_type, staff.joining_date, year)
        if days > 0 and entitled(staff, leave_type):
            LeaveEntry.objects.create(staff=staff, leave_type=leave_type, leave_year=year, kind=LeaveEntry.Kind.JOINED,
                                      days=days, note=staff.joining_date.strftime("%d-%m-%Y"), created_by=actor)


def next_year_plan(today=None):
    """What "Start the new leave year" will do. None when no leave year is set up yet."""
    today = today or timezone.localdate()
    year = current_year()
    if year is None:
        return None
    start = year.end_date + datetime.timedelta(days=1)
    end = year_end(start)
    staff = list(StaffMember.objects.filter(status=StaffStatus.WORKING, joining_date__lte=end).order_by("full_name"))
    left = balances_by_staff(year)
    kinds, rows = [], []
    for leave_type in LeaveType.objects.filter(is_active=True, days_per_year__isnull=False):
        line = {"type": leave_type, "staff": 0, "given": ZERO, "carried": ZERO}
        for s in staff:
            if not entitled(s, leave_type):
                continue
            if s.joining_date > start:
                give, kind = joining_share(leave_type, s.joining_date, LeaveYear(start_date=start, end_date=end)), LeaveEntry.Kind.JOINED
            else:
                give, kind = leave_type.days_per_year, LeaveEntry.Kind.YEARLY
            carry = ZERO
            if leave_type.carry_forward_max is not None:
                carry = min(max(left.get((s.pk, leave_type.pk), ZERO), ZERO), leave_type.carry_forward_max)
            if give or carry:
                rows.append({"staff": s, "type": leave_type, "give": give, "kind": kind, "carry": carry})
                line["staff"] += 1
                line["given"] += give
                line["carried"] += carry
        kinds.append(line)
    # Leave of the old year still waiting would be decided after its days were carried forward.
    waiting_old = Leave.objects.filter(leave_year=year, status=Leave.Status.WAITING).count()
    return {"year": year, "start": start, "end": end, "ready": today >= start, "kinds": kinds, "rows": rows,
            "staff_count": len(staff), "waiting_old": waiting_old}


@transaction.atomic
def start_next_year(*, request):
    LeaveYear.objects.select_for_update().filter(is_current=True).first()  # one at a time
    plan = next_year_plan()
    if plan is None:
        raise NotAllowed(_("Set up the leave year first."))
    if not plan["ready"]:
        raise NotAllowed(_("The new leave year can be started on or after %(d)s.") % {"d": plan["start"].strftime("%d-%m-%Y")})
    if plan["waiting_old"]:
        raise NotAllowed(_("First approve or refuse the leave of the old year that is still waiting."))
    if not plan["kinds"]:
        raise NotAllowed(_("Add the kinds of leave first."))
    old = plan["year"]
    old.is_current = False
    old.save(update_fields=["is_current", "updated_at"])
    new = LeaveYear.objects.create(start_date=plan["start"], end_date=plan["end"], is_current=True, started_by=request.user)
    for row in plan["rows"]:
        if row["carry"]:
            LeaveEntry.objects.create(staff=row["staff"], leave_type=row["type"], leave_year=new, kind=LeaveEntry.Kind.CARRIED,
                                      days=row["carry"], created_by=request.user)
        if row["give"]:
            LeaveEntry.objects.create(staff=row["staff"], leave_type=row["type"], leave_year=new, kind=row["kind"],
                                      days=row["give"], created_by=request.user)
    audit.record("leave_year_started", request=request, target=new, changes={
        "from": str(new.start_date), "to": str(new.end_date), "staff": plan["staff_count"],
        "kinds": {line["type"].code: {"given": str(line["given"]), "carried": str(line["carried"])} for line in plan["kinds"]}})
    return new


# --- Balances ------------------------------------------------------------------------------------------------------


def balances_by_staff(year, staff=None):
    """{(staff id, leave type id): days left} in `year`."""
    rows = LeaveEntry.objects.filter(leave_year=year)
    if staff is not None:
        rows = rows.filter(staff=staff)
    return {(r["staff_id"], r["leave_type_id"]): r["left"] for r in rows.values("staff_id", "leave_type_id").annotate(left=Sum("days"))}


def balance(staff, leave_type, year):
    return LeaveEntry.objects.filter(staff=staff, leave_type=leave_type, leave_year=year).aggregate(s=Sum("days"))["s"] or ZERO


def waiting_days(staff, leave_type, year, exclude=None):
    rows = Leave.objects.filter(staff=staff, leave_type=leave_type, leave_year=year, status=Leave.Status.WAITING)
    if exclude is not None:
        rows = rows.exclude(pk=exclude.pk)
    return rows.aggregate(s=Sum("days"))["s"] or ZERO


def staff_balances(staff, year):
    """One line per kind of leave for the staff page: given, carried, taken, waiting, left."""
    if year is None:
        return []
    entries = {}
    for e in LeaveEntry.objects.filter(staff=staff, leave_year=year):
        line = entries.setdefault(e.leave_type_id, {k: ZERO for k in LeaveEntry.Kind.values})
        line[e.kind] += e.days
    waiting = {r["leave_type_id"]: r["s"] for r in Leave.objects.filter(staff=staff, leave_year=year, status=Leave.Status.WAITING)
               .values("leave_type_id").annotate(s=Sum("days"))}
    out = []
    for leave_type in LeaveType.objects.all():
        e = entries.get(leave_type.pk)
        if e is None and not (leave_type.is_active and entitled(staff, leave_type)) and leave_type.pk not in waiting:
            continue
        e = e or {k: ZERO for k in LeaveEntry.Kind.values}
        taken = -(e[LeaveEntry.Kind.TAKEN] + e[LeaveEntry.Kind.RETURNED])
        left = sum(e.values(), ZERO)
        out.append({"type": leave_type, "opening": e[LeaveEntry.Kind.OPENING],
                    "given": e[LeaveEntry.Kind.YEARLY] + e[LeaveEntry.Kind.JOINED], "carried": e[LeaveEntry.Kind.CARRIED],
                    "taken": taken, "waiting": waiting.get(leave_type.pk, ZERO), "left": left,
                    "free": left - waiting.get(leave_type.pk, ZERO)})
    return out


# --- Opening balances ------------------------------------------------------------------------------------------------


def opening_lines(leave_type, year):
    """Working staff who can take this kind of leave, with their balance now."""
    left = balances_by_staff(year)
    staff = StaffMember.objects.filter(status=StaffStatus.WORKING).select_related("department").order_by("department__name", "full_name")
    return [{"staff": s, "left": left.get((s.pk, leave_type.pk), ZERO)} for s in staff if entitled(s, leave_type)]


@transaction.atomic
def set_opening_balances(*, request, leave_type, year, changes):
    """changes: [{"staff", "old", "new"}]. Adds one entry per person so the balance becomes the typed number."""
    if not year.is_current:
        raise NotAllowed(_("Opening balances can only be typed for the current leave year."))
    for c in changes:
        now = balance(c["staff"], leave_type, year)
        if now != c["old"]:
            raise NotAllowed(_("A balance changed while you were checking. Please type the balances again."))
        LeaveEntry.objects.create(staff=c["staff"], leave_type=leave_type, leave_year=year, kind=LeaveEntry.Kind.OPENING,
                                  days=c["new"] - now, note=_("Balance set to %(n)s") % {"n": days_text(c["new"])},
                                  created_by=request.user)
    audit.record("leave_opening_balances", request=request, target=leave_type, changes={
        "year": str(year), "lines": len(changes)})


# --- Adding a leave ------------------------------------------------------------------------------------------------


def working_days(staff, start, end):
    """The days of [start, end] that count as leave: working days while the person is on the roll."""
    holidays = {h.day: h.name for h in Holiday.objects.filter(day__range=(start, end))}
    rules = calendar._rules()
    out = []
    day = start
    while day <= end:
        on_roll = day >= staff.joining_date and (staff.left_on is None or day <= staff.left_on)
        if on_roll and calendar.day_kind(day, rules, holidays)[0] == calendar.WORKING:
            out.append(day)
        day += datetime.timedelta(days=1)
    return out


def check_leave(staff, leave_type, start, end, half, today=None):
    """(days, problems, notes) for a new leave. Nothing is saved."""
    today = today or timezone.localdate()
    problems, notes = [], []
    year = current_year()
    if year is None:
        return ZERO, [_("The leave year is not set up yet. The head sets it up on Data tools → Leave year.")], notes
    if end < start:
        return ZERO, [_("The last day cannot be before the first day.")], notes
    if half and start != end:
        problems.append(_("A half day is for one day only: the first and last day must be the same."))
    if half and not leave_type.half_days:
        problems.append(_("%(kind)s cannot be taken for half a day.") % {"kind": leave_type.name})
    if not leave_type.is_active:
        problems.append(_("%(kind)s is no longer in use.") % {"kind": leave_type.name})
    if not entitled(staff, leave_type):
        problems.append(_("%(kind)s is for permanent staff only.") % {"kind": leave_type.name})
    if end > year.end_date and today > year.end_date:
        problems.append(_("The new leave year has not been started yet. The head starts it on Data tools → Leave year."))
    elif start < year.start_date or end > year.end_date:
        problems.append(_("The leave must be inside the current leave year (%(a)s to %(b)s). A leave that runs into the next "
                          "year is added as two leaves, once the new leave year is started.") % {
            "a": year.start_date.strftime("%d-%m-%Y"), "b": year.end_date.strftime("%d-%m-%Y")})
    window = attendance.change_window(today)
    if start < window:
        problems.append(_("Leave from before %(d)s can no longer be added.") % {"d": window.strftime("%d-%m-%Y")})
    if not staff.is_working:
        problems.append(_("This person has left the institute."))
    elif start < staff.joining_date:
        problems.append(_("The leave starts before the joining date (%(d)s).") % {"d": staff.joining_date.strftime("%d-%m-%Y")})
    overlap = Leave.objects.filter(staff=staff, status__in=[Leave.Status.WAITING, Leave.Status.APPROVED],
                                   start__lte=end, end__gte=start).first()
    if overlap:
        problems.append(_("%(name)s already has leave from %(a)s to %(b)s (%(status)s).") % {
            "name": staff.full_name, "a": overlap.start.strftime("%d-%m-%Y"), "b": overlap.end.strftime("%d-%m-%Y"),
            "status": overlap.get_status_display()})
    days = Decimal(len(working_days(staff, start, end)))
    if half and days:
        days = HALF
    if not days and not problems:
        problems.append(_("These days are all holidays or weekly days off, so no leave is needed."))
    if leave_type.limited and days and not problems:
        left = balance(staff, leave_type, year)
        waiting = waiting_days(staff, leave_type, year)
        if days > left - waiting:
            problems.append(_("Not enough %(kind)s left: %(left)s days left%(waiting)s, and this leave is %(days)s days. "
                              "Take the rest as another kind of leave (for example leave without pay).") % {
                "kind": leave_type.name, "left": days_text(left), "days": days_text(days),
                "waiting": (_(", of which %(n)s are waiting for approval") % {"n": days_text(waiting)}) if waiting else ""})
        else:
            notes.append(_("%(kind)s left before this leave: %(left)s days. After it: %(after)s days.") % {
                "kind": leave_type.name, "left": days_text(left - waiting), "after": days_text(left - waiting - days)})
    if leave_type.max_per_leave is not None and days > leave_type.max_per_leave and not problems:
        problems.append(_("%(kind)s is at most %(n)s days for one leave.") % {
            "kind": leave_type.name, "n": days_text(leave_type.max_per_leave)})
    if leave_type.certificate_after and days > leave_type.certificate_after:
        notes.append(_("More than %(n)s days in a row: a certificate is needed. Keep it in the staff file.") % {
            "n": leave_type.certificate_after})
    if not leave_type.paid:
        notes.append(_("This leave is not paid."))
    return days, problems, notes


@transaction.atomic
def add_leave(*, request, staff, leave_type, start, end, half="", reason=""):
    StaffMember.objects.select_for_update().filter(pk=staff.pk).first()  # one leave of a person at a time
    days, problems, _notes = check_leave(staff, leave_type, start, end, half)
    if problems:
        raise NotAllowed(problems[0])
    leave = Leave.objects.create(staff=staff, leave_type=leave_type, leave_year=current_year(), start=start, end=end, half=half,
                                 days=days, reason=reason.strip(), entered_by=request.user)
    audit.record("leave_added", request=request, target=leave, changes={
        "kind": leave_type.code, "from": str(start), "to": str(end), "days": str(days)})
    return leave


# --- Approving, refusing, cancelling --------------------------------------------------------------------------------

OWN, NOT_LINKED = "own", "not_linked"


def own_leave(user, leave):
    """OWN if this is the user's own leave, NOT_LINKED if the portal cannot tell (login not linked), else None."""
    staff = leave.staff
    if staff.user_id == user.pk or (staff.email and user.email and staff.email.lower() == user.email.lower()):
        return OWN
    if not StaffMember.objects.filter(user=user).exists():
        return NOT_LINKED
    return None


def decision_refusal(user, leave, today=None, on_purpose=False):
    """Why this person cannot approve or refuse this leave now, or None. `on_purpose`: see apps/core/same_person.py."""
    if leave.status != Leave.Status.WAITING:
        return _("This leave is no longer waiting for approval (%(s)s).") % {"s": leave.get_status_display()}
    if own_leave(user, leave) == OWN:  # different-person rule OWN_LEAVE
        refusal = same_person.refusal(user, _(
            "This is your own leave. Nobody approves or refuses their own leave: the chairman decides the head's leave."),
            on_purpose=on_purpose)
        if refusal:
            return refusal
    if leave.start < attendance.change_window(today):
        return _("This leave is too old to approve now. Cancel it and talk to the head.")
    return None


def _lock(leave):
    return Leave.objects.select_for_update().select_related("staff", "leave_type", "leave_year").get(pk=leave.pk)


@transaction.atomic
def approve(*, request, leave, not_own_confirmed=False, on_purpose=False):
    leave = _lock(leave)
    refusal = decision_refusal(request.user, leave, on_purpose=on_purpose)
    if refusal:
        raise NotAllowed(refusal)
    who = own_leave(request.user, leave)
    if who == NOT_LINKED and not not_own_confirmed:
        raise NotAllowed(_("Please tick the box to confirm that this is not your own leave."))
    t = leave.leave_type
    if t.limited and leave.days > balance(leave.staff, t, leave.leave_year):
        raise NotAllowed(_("Not enough %(kind)s left for this leave. Refuse it, or cancel it and add it again as another kind.") % {
            "kind": t.name})
    leave.status, leave.decided_by, leave.decided_at = Leave.Status.APPROVED, request.user, timezone.now()
    leave.approver_not_linked = who == NOT_LINKED
    leave.save()
    LeaveEntry.objects.create(staff=leave.staff, leave_type=t, leave_year=leave.leave_year, kind=LeaveEntry.Kind.TAKEN,
                              days=-leave.days, leave=leave, created_by=request.user)
    _mark_attendance(request, leave)
    audit.record("leave_approved", request=request, target=leave, changes={
        "kind": t.code, "days": str(leave.days), "approver_linked": who != NOT_LINKED})
    if who == OWN:
        same_person.record(request, same_person.OWN_LEAVE, leave, decision="approved")
    return leave


def _mark_attendance(request, leave):
    today = timezone.localdate()
    status = AttendanceStatus.HALF_DAY if leave.half else AttendanceStatus.ON_LEAVE
    note = f"{leave.leave_type.code} ½" if leave.half else leave.leave_type.code
    for day in working_days(leave.staff, leave.start, leave.end):
        mark = StaffAttendance.objects.select_for_update().filter(staff=leave.staff, day=day).first()
        if mark is None:
            StaffAttendance.objects.create(staff=leave.staff, day=day, status=status, note=note,
                                           source=StaffAttendance.Source.LEAVE, marked_by=request.user)
            continue
        if mark.status != status and day < today:
            AttendanceChange.objects.create(staff=leave.staff, day=day, from_status=mark.status, to_status=status,
                                            reason=_("Leave approved (%(kind)s)") % {"kind": leave.leave_type.code},
                                            changed_by=request.user)
        mark.status, mark.note, mark.source = status, note, StaffAttendance.Source.LEAVE
        mark.marked_by, mark.marked_at = request.user, timezone.now()
        mark.save()


@transaction.atomic
def refuse(*, request, leave, note, on_purpose=False):
    leave = _lock(leave)
    refusal = decision_refusal(request.user, leave, on_purpose=on_purpose)
    if refusal:
        raise NotAllowed(refusal)
    if not note.strip():
        raise NotAllowed(_("Please write why the leave is refused."))
    leave.status, leave.decided_by, leave.decided_at = Leave.Status.REFUSED, request.user, timezone.now()
    leave.decision_note = note.strip()[:300]
    leave.approver_not_linked = own_leave(request.user, leave) == NOT_LINKED
    leave.save()
    audit.record("leave_refused", request=request, target=leave, changes={"kind": leave.leave_type.code})
    if own_leave(request.user, leave) == OWN:
        same_person.record(request, same_person.OWN_LEAVE, leave, decision="refused")


def cancel_refusal(leave, today=None):
    today = today or timezone.localdate()
    if leave.status not in (Leave.Status.WAITING, Leave.Status.APPROVED):
        return _("Only a leave that is waiting or approved can be cancelled.")
    if leave.status == Leave.Status.APPROVED and leave.start < today:
        return _("This leave has already started, so it cannot be cancelled.")
    return None


@transaction.atomic
def cancel(*, request, leave, reason):
    leave = _lock(leave)
    refusal = cancel_refusal(leave)
    if refusal:
        raise NotAllowed(refusal)
    if not reason.strip():
        raise NotAllowed(_("Please write why the leave is cancelled."))
    was_approved = leave.status == Leave.Status.APPROVED
    leave.status, leave.cancelled_by, leave.cancelled_at = Leave.Status.CANCELLED, request.user, timezone.now()
    leave.cancel_reason = reason.strip()[:300]
    leave.save()
    if was_approved:
        LeaveEntry.objects.create(staff=leave.staff, leave_type=leave.leave_type, leave_year=leave.leave_year,
                                  kind=LeaveEntry.Kind.RETURNED, days=leave.days, leave=leave, created_by=request.user)
        # The leave has not started, so its marks are today or later: they are simply removed.
        StaffAttendance.objects.filter(staff=leave.staff, day__range=(leave.start, leave.end),
                                       source=StaffAttendance.Source.LEAVE).delete()
    audit.record("leave_cancelled", request=request, target=leave, changes={
        "kind": leave.leave_type.code, "was_approved": was_approved})


def waiting_count():
    return Leave.objects.filter(status=Leave.Status.WAITING).count()

