"""Daily staff attendance and the monthly attendance sheet."""

import datetime

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.core.fields import DateDMYField
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm

from . import attendance, calendar
from .models import AttendanceStatus, Department


def _day(value):
    try:
        return DateDMYField(required=False).clean(value or "") or timezone.localdate()
    except ValidationError:
        return timezone.localdate()


def _url(day, on_duty=False):
    query = {"day": day.strftime("%d-%m-%Y")}
    if on_duty:
        query["on_duty"] = "1"
    return f"{reverse('staff:attendance')}?{urlencode(query)}"


class AttendanceDayView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_ATTENDANCE

    def _page(self, request, day, on_duty, errors=(), wanted=None):
        sheet = attendance.day_sheet(day)
        for line in sheet["lines"]:
            mark = line["mark"]
            chosen = wanted.get(line["staff"].pk) if wanted else None
            line["value"] = chosen[0] if chosen else (mark.status if mark else "")
            line["note"] = chosen[1] if chosen else (mark.note if mark else "")
        return render(request, "staff/attendance_day.html", {
            "sheet": sheet, "day": day, "on_duty": on_duty, "errors": errors,
            "refusal": attendance.edit_refusal(day), "choices": [(s, AttendanceStatus(s).label) for s in attendance.BY_HAND],
            "show_marking": sheet["kind"] == calendar.WORKING or on_duty or any(l["mark"] for l in sheet["lines"]),
            "previous": day - datetime.timedelta(days=1), "next": day + datetime.timedelta(days=1),
            "today": timezone.localdate()})

    def get(self, request):
        return self._page(request, _day(request.GET.get("day")), request.GET.get("on_duty") == "1")

    def post(self, request):
        day = _day(request.POST.get("day"))
        on_duty = request.POST.get("on_duty") == "1"
        step = request.POST.get("step", "")
        if step == "everyone_check":
            sheet = attendance.day_sheet(day)
            on_leave = sheet["counts"][AttendanceStatus.ON_LEAVE]
            return render(request, "confirm.html", {
                "title": _("Mark %(n)s staff present for %(d)s?") % {"n": sheet["not_marked"], "d": day.strftime("%d-%m-%Y")},
                "lines": ([_("%(n)s staff already marked (%(leave)s of them on leave) are not changed.") % {
                    "n": sheet["total"] - sheet["not_marked"], "leave": on_leave}] if sheet["total"] > sheet["not_marked"] else [])
                + [_("Afterwards, change only the staff who are absent, late or here for half a day.")],
                "yes_label": _("Yes, mark them present"), "back_url": _url(day, on_duty),
                "extra_hidden": {"day": day.strftime("%d-%m-%Y"), "step": "everyone_save", "on_duty": "1" if on_duty else ""}})
        if step == "everyone_save":
            try:
                n = attendance.mark_everyone_present(request=request, day=day)
            except attendance.NotAllowed as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, _("%(n)s staff were marked present.") % {"n": n})
            return redirect(_url(day, on_duty))
        wanted = {}
        for key, value in request.POST.items():
            if key.startswith("status_") and key[7:].isdigit():
                wanted[int(key[7:])] = (value, request.POST.get(f"note_{key[7:]}", "").strip()[:200])
        changes = attendance.plan_changes(day, wanted)
        if step == "edit":
            return self._page(request, day, on_duty, wanted=wanted)
        if not changes:
            messages.info(request, _("Nothing was changed."))
            return redirect(_url(day, on_duty))
        refusal = attendance.edit_refusal(day)
        if refusal:
            return self._page(request, day, on_duty, errors=[refusal], wanted=wanted)
        reason = request.POST.get("reason", "").strip()
        needs_reason = attendance.reason_needed(day, changes)
        if step == "save" and (reason or not needs_reason):
            try:
                attendance.save_changes(request=request, day=day, changes=changes, reason=reason)
            except attendance.NotAllowed as exc:
                return self._page(request, day, on_duty, errors=[str(exc)], wanted=wanted)
            messages.success(request, _("%(n)s changes were saved.") % {"n": len(changes)})
            return redirect(_url(day, on_duty))
        return render(request, "staff/attendance_check.html", {
            "day": day, "on_duty": on_duty, "changes": changes, "needs_reason": needs_reason,
            "reason_missing": step == "save" and needs_reason and not reason, "reason": reason})


class MonthSheetView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_VIEW

    def get(self, request):
        year, month = attendance.month_bounds(request.GET.get("month"))
        dep = request.GET.get("department", "")
        department = Department.objects.filter(pk=dep).first() if dep.isdigit() else None
        sheet = attendance.month_sheet(year, month, department=department)
        first = datetime.date(year, month, 1)
        months = attendance.recent_months()
        n = len(sheet["rows"])
        return live_list(request, "staff/attendance_month.html", "staff/_attendance_month_results.html", {
            "sheet": sheet, "first": first, "department": department, "departments": Department.objects.all(),
            "months": months, "as_of": timezone.localtime()},
            found=ngettext("%(n)s staff member on the sheet", "%(n)s staff members on the sheet", n) % {"n": n},
            heading=_("Monthly attendance sheet: %(m)s") % {"m": date_format(first, "F Y")})
