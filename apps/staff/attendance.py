"""
Daily staff attendance and the monthly sheet. Every write goes through here (with the activity log).

- Everyone starts as "Not marked". "Mark everyone present" marks only those not marked yet.
- Then only the exceptions are changed. "On leave" is never marked by hand: it comes from an
  approved leave (leave.py), and marks from a leave (also a half-day leave) are not changed here.
- Today can be changed freely. An earlier day (this month or last month) needs a reason when a mark
  changes, and each change is kept in AttendanceChange. Older days can no longer be changed.
- On a holiday or weekly day off no attendance is needed, but staff on duty can still be marked.
"""

import datetime
from collections import OrderedDict
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit

from . import calendar
from .models import AttendanceChange, AttendanceStatus, StaffAttendance, StaffMember, StaffStatus

BY_HAND = [AttendanceStatus.PRESENT, AttendanceStatus.ABSENT, AttendanceStatus.HALF_DAY, AttendanceStatus.LATE]
LETTERS = {AttendanceStatus.PRESENT: "P", AttendanceStatus.ABSENT: "A", AttendanceStatus.HALF_DAY: "½",
           AttendanceStatus.LATE: "LT", AttendanceStatus.ON_LEAVE: "L"}
# How much of a day each mark counts as present.
PRESENT_VALUE = {AttendanceStatus.PRESENT: Decimal(1), AttendanceStatus.LATE: Decimal(1),
                 AttendanceStatus.HALF_DAY: Decimal("0.5")}


class NotAllowed(Exception):
    pass


def on_roll(day):
    """Staff working on `day`: joined on or before it, and not left before it."""
    return (StaffMember.objects.filter(joining_date__lte=day)
            .filter(Q(status=StaffStatus.WORKING) | Q(left_on__gte=day))
            .select_related("department", "designation").order_by("department__name", "full_name"))


def change_window(today=None):
    """The first day that can still be changed: the 1st of last month."""
    today = today or timezone.localdate()
    first = today.replace(day=1)
    return (first - datetime.timedelta(days=1)).replace(day=1)


def edit_refusal(day, today=None):
    today = today or timezone.localdate()
    if day > today:
        return _("Attendance cannot be marked for a day in the future.")
    if day < change_window(today):
        return _("Attendance from before %(d)s can no longer be changed.") % {"d": change_window(today).strftime("%d-%m-%Y")}
    return None


def day_sheet(day):
    """The day: kind (working / holiday / off), and one line per staff member on the roll with their mark."""
    kind, words = calendar.day_kind(day)
    staff = list(on_roll(day))
    marks = {a.staff_id: a for a in StaffAttendance.objects.filter(day=day, staff__in=staff)}
    lines = [{"staff": s, "mark": marks.get(s.pk)} for s in staff]
    counts = OrderedDict((status, 0) for status in AttendanceStatus.values)
    for line in lines:
        if line["mark"]:
            counts[line["mark"].status] += 1
    return {"day": day, "kind": kind, "words": words, "lines": lines, "counts": counts,
            "not_marked": sum(1 for line in lines if not line["mark"]), "total": len(lines)}


@transaction.atomic
def mark_everyone_present(*, request, day):
    refusal = edit_refusal(day)
    if refusal:
        raise NotAllowed(refusal)
    sheet = day_sheet(day)
    added = 0
    for line in sheet["lines"]:
        if line["mark"] is None:
            StaffAttendance.objects.create(staff=line["staff"], day=day, status=AttendanceStatus.PRESENT,
                                           marked_by=request.user)
            added += 1
    audit.record("staff_marked_present", request=request, changes={"day": str(day), "marked": added})
    return added


def plan_changes(day, wanted):
    """
    wanted: {staff id: (status or "", note)} from the page. Returns the lines that change:
    [{"staff", "old", "new", "note"}]. "On leave" lines and "" (not marked) are never changed here.
    """
    sheet = day_sheet(day)
    out = []
    for line in sheet["lines"]:
        s, mark = line["staff"], line["mark"]
        if s.pk not in wanted:
            continue
        status, note = wanted[s.pk]
        if mark and (mark.status == AttendanceStatus.ON_LEAVE or mark.source == StaffAttendance.Source.LEAVE):
            continue  # comes from an approved leave
        if status not in BY_HAND:
            continue
        if mark is None or mark.status != status or (note or "") != mark.note:
            out.append({"staff": s, "old": mark.status if mark else "", "new": status, "note": note or "",
                        "label_old": AttendanceStatus(mark.status).label if mark else _("Not marked"),
                        "label_new": AttendanceStatus(status).label})
    return out


def reason_needed(day, changes, today=None):
    today = today or timezone.localdate()
    return day < today and any(c["old"] and c["old"] != c["new"] for c in changes)


@transaction.atomic
def save_changes(*, request, day, changes, reason=""):
    refusal = edit_refusal(day)
    if refusal:
        raise NotAllowed(refusal)
    if reason_needed(day, changes) and not reason.strip():
        raise NotAllowed(_("This is an earlier day, so please write why the marks are changed."))
    for c in changes:
        mark = StaffAttendance.objects.select_for_update().filter(staff=c["staff"], day=day).first()
        if mark is None:
            StaffAttendance.objects.create(staff=c["staff"], day=day, status=c["new"], note=c["note"], marked_by=request.user)
            continue
        if mark.status == AttendanceStatus.ON_LEAVE or mark.source == StaffAttendance.Source.LEAVE:
            continue
        if mark.status != c["new"] and day < timezone.localdate():
            AttendanceChange.objects.create(staff=c["staff"], day=day, from_status=mark.status, to_status=c["new"],
                                            reason=reason, changed_by=request.user)
        mark.status, mark.note, mark.marked_by, mark.marked_at = c["new"], c["note"], request.user, timezone.now()
        mark.source = StaffAttendance.Source.BY_HAND
        mark.save()
    audit.record("staff_attendance_changed", request=request, changes={
        "day": str(day), "lines": len(changes), "reason": reason[:200]})


# --- The monthly sheet -------------------------------------------------------------------------------------------


def month_sheet(year, month, department=None, staff=None, today=None):
    """
    {"days": [(date, kind, words)], "rows": [{"staff", "cells": [letter], "totals": {...}}]}.
    Letters: P, A, ½, LT, leave code, H (holiday), – (weekly day off), ? (not marked), "" (not on the roll or future).
    """
    today = today or timezone.localdate()
    days = calendar.month_days(year, month)
    first, last = days[0][0], days[-1][0]
    people = (StaffMember.objects.filter(joining_date__lte=last).filter(Q(status=StaffStatus.WORKING) | Q(left_on__gte=first))
              .select_related("department", "designation").order_by("department__name", "full_name"))
    if department:
        people = people.filter(department=department)
    if staff is not None:
        people = people.filter(pk=staff.pk)
    people = list(people)
    marks = {(a.staff_id, a.day): a for a in StaffAttendance.objects.filter(day__range=(first, last), staff__in=people)}
    rows = []
    for s in people:
        cells = []
        totals = {"present": Decimal(0), "absent": 0, "half": 0, "late": 0, "leave": Decimal(0), "not_marked": 0}
        for day, kind, _words in days:
            if day < s.joining_date or (s.left_on and day > s.left_on):
                cells.append("")
                continue
            mark = marks.get((s.pk, day))
            if mark:
                letter = LETTERS[mark.status]
                if mark.status == AttendanceStatus.ON_LEAVE:
                    totals["leave"] += 1
                totals["present"] += PRESENT_VALUE.get(mark.status, Decimal(0))
                totals["absent"] += mark.status == AttendanceStatus.ABSENT
                totals["half"] += mark.status == AttendanceStatus.HALF_DAY
                totals["late"] += mark.status == AttendanceStatus.LATE
                cells.append(letter)
            elif kind == calendar.HOLIDAY:
                cells.append("H")
            elif kind == calendar.OFF:
                cells.append("–")
            elif day > today:
                cells.append("")
            else:
                cells.append("?")
                totals["not_marked"] += 1
        rows.append({"staff": s, "cells": cells, "totals": totals})
    return {"days": days, "rows": rows, "first": first, "last": last}


def recent_months(today=None, count=13):
    """The first day of this month and the 12 months before it, newest first."""
    d = (today or timezone.localdate()).replace(day=1)
    out = []
    for _i in range(count):
        out.append(d)
        d = (d - datetime.timedelta(days=1)).replace(day=1)
    return out


def month_bounds(value, today=None):
    """'2026-11' -> (2026, 11); anything else -> this month."""
    today = today or timezone.localdate()
    try:
        d = datetime.datetime.strptime(value or "", "%Y-%m").date()
        return d.year, d.month
    except ValueError:
        return today.year, today.month

