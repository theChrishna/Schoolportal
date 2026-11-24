import datetime

from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views import View

from apps.core import audit
from apps.core.exports import XLSX_CONTENT_TYPE
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm

from . import calendar, importer, services
from .forms import (DateReasonForm, HolidayForm, JobForm, NameForm, StaffForm, StaffImportForm, WorkingWeekForm)
from .models import Department, Designation, Holiday, JobKind, StaffImport, StaffMember, StaffStatus, WorkingWeek

CONFIRM = "scholarships/confirm.html"


class ViewStaff(InstitutePermissionRequiredMixin):
    permission_required = Perm.STAFF_VIEW


class EditStaff(InstitutePermissionRequiredMixin):
    permission_required = Perm.STAFF_EDIT


# --- Staff list and page ----------------------------------------------------------------------------------------


class StaffListView(ViewStaff, View):
    def get(self, request):
        q = " ".join(request.GET.get("q", "").split())[:100]
        status = request.GET.get("status", StaffStatus.WORKING)
        department = request.GET.get("department", "")
        staff = StaffMember.objects.select_related("department", "designation")
        if status in StaffStatus.values:
            staff = staff.filter(status=status)
        if department.isdigit():
            staff = staff.filter(department_id=int(department))
        if q:
            staff = staff.filter(Q(full_name__icontains=q) | Q(staff_number__icontains=q) | Q(phone__icontains=q))
        staff = staff.order_by("department__name", "full_name")
        printing = request.GET.get("print") == "1"
        if printing:
            audit.record("staff_list_printed", request=request, changes={"rows": staff.count()})
        staff = list(staff)
        return live_list(request, "staff/list.html", "staff/_results.html", {
            "staff": staff, "q": q, "status": status, "department": department, "printing": printing,
            "departments": Department.objects.all(), "statuses": StaffStatus.choices,
            "can_edit": request.tenant.can(Perm.STAFF_EDIT)},
            found=ngettext("%(n)s staff member found", "%(n)s staff members found", len(staff)) % {"n": len(staff)},
            allow_live=not printing)


class StaffDetailView(ViewStaff, View):
    TABS = [("details", gettext_lazy("Details")), ("attendance", gettext_lazy("Attendance")), ("leave", gettext_lazy("Leave")),
            ("history", gettext_lazy("History"))]

    def get(self, request, pk):
        staff = get_object_or_404(StaffMember.objects.select_related("department", "designation", "user"), pk=pk)
        tab = request.GET.get("tab", "details")
        if tab not in dict(self.TABS):
            tab = "details"
        extra = {}
        if tab == "attendance":
            from . import attendance

            year, month = attendance.month_bounds(request.GET.get("month"))
            extra = {"sheet": attendance.month_sheet(year, month, staff=staff), "first": datetime.date(year, month, 1),
                     "months": attendance.recent_months(),
                     "changes": staff.attendance_changes.select_related("changed_by")[:20]}
        elif tab == "leave":
            from .views_leave import staff_leave_tab

            extra = staff_leave_tab(request, staff)
        return render(request, "staff/detail.html", {
            **extra,
            "s": staff, "tabs": self.TABS, "tab": tab, "history": staff.changes.select_related("changed_by"),
            "can_edit": request.tenant.can(Perm.STAFF_EDIT)})


def _staff_page(request, form, title, back_url, submit, extra=None):
    ctx = {"form": form, "title": title, "back_url": back_url, "submit": submit}
    ctx.update(extra or {})
    return render(request, "form_page.html", ctx)


class StaffCreateView(EditStaff, View):
    def _page(self, request, form):
        return _staff_page(request, form, _("Add a staff member"), reverse("staff:list"), _("Save the staff member"),
                           {"next_label": _("Save and add the next staff member"),
                            "intro": [_("Only what is needed. No Aadhaar number and no bank details.")]})

    def get(self, request):
        return self._page(request, StaffForm(institute=request.tenant.institute))

    def post(self, request):
        form = StaffForm(request.POST, institute=request.tenant.institute)
        if form.is_valid():
            data = {k: v for k, v in form.cleaned_data.items() if k != "login_email"}
            data["user"] = form.cleaned_data["login_email"]
            staff = services.create_staff(request=request, data=data)
            messages.success(request, _("%(name)s was added.") % {"name": staff.full_name})
            if request.POST.get("then") == "next":
                return redirect("staff:create")
            return redirect(staff)
        return self._page(request, form)


class StaffUpdateView(EditStaff, View):
    def _page(self, request, form, staff):
        return _staff_page(request, form, _("Change details: %(name)s") % {"name": staff.full_name},
                           staff.get_absolute_url(), _("Save changes"),
                           {"intro": [_("Department, designation and kind of job are changed with “Change job”.")]})

    def get(self, request, pk):
        staff = get_object_or_404(StaffMember, pk=pk)
        return self._page(request, StaffForm(instance=staff, institute=request.tenant.institute), staff)

    def post(self, request, pk):
        staff = get_object_or_404(StaffMember, pk=pk)
        form = StaffForm(request.POST, instance=staff, institute=request.tenant.institute)
        if form.is_valid():
            obj = form.save(commit=False)
            old_user = staff.user_id
            obj.user = form.cleaned_data["login_email"]
            obj.save()
            changed = list(form.changed_data)
            if (obj.user_id or None) == (old_user or None) and "login_email" in changed:
                changed.remove("login_email")
            services.record_update(request, obj, changed)
            messages.success(request, _("The changes were saved."))
            return redirect(obj)
        return self._page(request, form, staff)


class JobChangeView(EditStaff, View):
    def _staff(self, pk):
        return get_object_or_404(StaffMember.objects.select_related("department", "designation"), pk=pk,
                                 status=StaffStatus.WORKING)

    def _page(self, request, form, staff):
        return _staff_page(request, form, _("Change job: %(name)s") % {"name": staff.full_name}, staff.get_absolute_url(),
                           _("Check"), {"intro": [_("Now: %(job)s") % {"job": _job_words(staff)}]})

    def get(self, request, pk):
        staff = self._staff(pk)
        return self._page(request, JobForm(initial={"department": staff.department, "designation": staff.designation,
                                                    "job_kind": staff.job_kind, "effective_date": timezone.localdate()}), staff)

    def post(self, request, pk):
        staff = self._staff(pk)
        form = JobForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, staff)
        d = form.cleaned_data
        if step == "save":
            try:
                services.change_job(request=request, staff=staff, department=d["department"], designation=d["designation"],
                                    job_kind=d["job_kind"], effective_date=d["effective_date"], reason=d["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, staff)
            messages.success(request, _("The job was changed."))
            return redirect(staff)
        new = StaffMember(department=d["department"], designation=d["designation"], job_kind=d["job_kind"])
        return render(request, CONFIRM, {"title": _("Is this right?"), "form": form, "yes_label": _("Yes, change the job"),
                                         "lines": [staff.full_name, _("From: %(job)s") % {"job": _job_words(staff)},
                                                   _("To: %(job)s, from %(d)s") % {"job": _job_words(new),
                                                                                   "d": d["effective_date"].strftime("%d-%m-%Y")},
                                                   _("Why: %(r)s") % {"r": d["reason"]}]})


def _job_words(staff):
    return " · ".join([str(staff.designation or _("no designation")), str(staff.department or _("no department")),
                       str(JobKind(staff.job_kind).label)])


class LeftView(EditStaff, View):
    """Left the institute, or (for someone who left) joined again."""

    rejoin = False

    def _staff(self, pk):
        return get_object_or_404(StaffMember, pk=pk, status=StaffStatus.LEFT if self.rejoin else StaffStatus.WORKING)

    def _page(self, request, form, staff):
        title = (_("Joined again: %(name)s") if self.rejoin else _("Left the institute: %(name)s")) % {"name": staff.full_name}
        return _staff_page(request, form, title, staff.get_absolute_url(), _("Check"), {"danger": not self.rejoin})

    def get(self, request, pk):
        form = DateReasonForm(initial={"day": timezone.localdate()})
        form.fields["day"].label = _("Joining date") if self.rejoin else _("Date left")
        return self._page(request, form, self._staff(pk))

    def post(self, request, pk):
        staff = self._staff(pk)
        form = DateReasonForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, staff)
        d = form.cleaned_data
        if step == "save":
            try:
                if self.rejoin:
                    services.rejoin(request=request, staff=staff, joining_date=d["day"], reason=d["reason"])
                else:
                    services.mark_left(request=request, staff=staff, left_on=d["day"], reason=d["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, staff)
            messages.success(request, _("Saved."))
            return redirect(staff)
        if self.rejoin:
            lines, yes = [_("%(name)s joins again on %(d)s.") % {"name": staff.full_name, "d": d["day"].strftime("%d-%m-%Y")}], _("Yes, save")
        else:
            lines = [_("%(name)s left the institute on %(d)s.") % {"name": staff.full_name, "d": d["day"].strftime("%d-%m-%Y")},
                     _("They will no longer be on the attendance list after that day.")]
            yes = _("Yes, they left")
        lines.append(_("Why: %(r)s") % {"r": d["reason"]})
        return render(request, CONFIRM, {"title": _("Is this right?"), "form": form, "yes_label": yes,
                                         "danger": not self.rejoin, "lines": lines})


# --- Data tools: departments and designations, holidays, working days ----------------------------------------------


class Lists(InstitutePermissionRequiredMixin):
    permission_required = Perm.STAFF_LISTS


class DepartmentsView(Lists, View):
    MODELS = {"department": Department, "designation": Designation}

    def get(self, request):
        return render(request, "staff/departments.html", {
            "departments": Department.objects.all(), "designations": Designation.objects.all(), "form": NameForm()})

    def post(self, request):
        model = self.MODELS.get(request.POST.get("what"))
        if model is None:
            raise Http404()
        if request.POST.get("toggle", "").isdigit():
            obj = get_object_or_404(model, pk=request.POST["toggle"])
            obj.is_active = not obj.is_active
            obj.save(update_fields=["is_active", "updated_at"])
            audit.record("staff_list_changed", request=request, target=obj, changes={"in_use": obj.is_active})
            return redirect("staff:departments")
        form = NameForm(request.POST)
        if form.is_valid():
            name = " ".join(form.cleaned_data["name"].split())
            if model.objects.filter(name__iexact=name).exists():
                messages.error(request, _("“%(name)s” is already on the list.") % {"name": name})
            else:
                obj = model.objects.create(name=name)
                audit.record("staff_list_changed", request=request, target=obj, changes={"added": name})
                messages.success(request, _("“%(name)s” was added.") % {"name": name})
        return redirect("staff:departments")


class HolidaysView(Lists, View):
    def _year(self, request):
        value = request.GET.get("year") or request.POST.get("year") or ""
        return int(value) if value.isdigit() and 2000 <= int(value) <= 2100 else timezone.localdate().year

    def _page(self, request, form, year):
        holidays = list(Holiday.objects.filter(day__year=year))
        # A year change asks this same view (GET) and gets only the list; adding a holiday is a normal form (POST).
        return live_list(request, "staff/holidays.html", "staff/_holidays_results.html", {
            "year": year, "form": form, "holidays": holidays,
            "years": range(timezone.localdate().year - 1, timezone.localdate().year + 2),
            "last_year_count": Holiday.objects.filter(day__year=year - 1).count()},
            found=ngettext("%(n)s holiday in %(y)s", "%(n)s holidays in %(y)s", len(holidays)) % {"n": len(holidays), "y": year},
            heading=_("Holidays %(year)s") % {"year": year}, allow_live=request.method == "GET")

    def get(self, request):
        return self._page(request, HolidayForm(), self._year(request))

    def post(self, request):
        year = self._year(request)
        form = HolidayForm(request.POST)
        if form.is_valid():
            h = Holiday.objects.create(day=form.cleaned_data["day"], name=form.cleaned_data["name"])
            audit.record("holiday_added", request=request, target=h, changes={"day": str(h.day), "name": h.name})
            messages.success(request, _("%(name)s on %(d)s was added.") % {"name": h.name, "d": h.day.strftime("%d-%m-%Y")})
            return redirect(f"{reverse('staff:holidays')}?year={h.day.year}")
        return self._page(request, form, year)


class HolidayRemoveView(Lists, View):
    def get(self, request, pk):
        h = get_object_or_404(Holiday, pk=pk)
        return render(request, "confirm.html", {
            "title": _("Remove the holiday %(name)s on %(d)s?") % {"name": h.name, "d": h.day.strftime("%d-%m-%Y")},
            "lines": [_("That day becomes a normal working day again (unless it is a weekly day off).")],
            "yes_label": _("Yes, remove the holiday"), "danger": True,
            "back_url": f"{reverse('staff:holidays')}?year={h.day.year}"})

    def post(self, request, pk):
        h = get_object_or_404(Holiday, pk=pk)
        year = h.day.year
        audit.record("holiday_removed", request=request, changes={"day": str(h.day), "name": h.name})
        h.delete()
        messages.success(request, _("The holiday was removed."))
        return redirect(f"{reverse('staff:holidays')}?year={year}")


class HolidayCopyView(Lists, View):
    """Copy last year's holiday names onto the same dates this year; the dates must then be checked."""

    def post(self, request):
        year = int(request.POST.get("year", timezone.localdate().year))
        added = 0
        for h in Holiday.objects.filter(day__year=year - 1):
            try:
                day = h.day.replace(year=year)
            except ValueError:  # 29 February
                continue
            if not Holiday.objects.filter(day=day).exists():
                Holiday.objects.create(day=day, name=h.name)
                added += 1
        audit.record("holidays_copied", request=request, changes={"year": year, "added": added})
        messages.success(request, _("%(n)s holidays were copied. Festival dates move every year: check each date now.") % {"n": added})
        return redirect(f"{reverse('staff:holidays')}?year={year}")


class WorkingDaysView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_SETUP

    def _page(self, request, form):
        today = timezone.localdate()
        rules = list(WorkingWeek.objects.all())
        return render(request, "staff/working_days.html", {
            "form": form, "rules": [(r, calendar.describe(r)) for r in rules],
            "now": calendar.describe(calendar.rule_on(today)), "default": not rules})

    def get(self, request):
        now = calendar.rule_on(timezone.localdate())
        return self._page(request, WorkingWeekForm(initial={"weekdays": [str(d) for d in now.weekdays],
                                                            "saturdays": now.saturdays,
                                                            "effective_from": timezone.localdate() + datetime.timedelta(days=1)}))

    def post(self, request):
        form = WorkingWeekForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form)
        d = form.cleaned_data
        rule = WorkingWeek(weekdays=sorted(int(x) for x in d["weekdays"]), saturdays=d["saturdays"],
                           effective_from=d["effective_from"])
        if step == "save":
            rule.created_by = request.user
            rule.save()
            audit.record("working_days_changed", request=request, changes={
                "from": str(rule.effective_from), "weekdays": rule.weekdays, "saturdays": rule.saturdays})
            messages.success(request, _("The working days were saved."))
            return redirect("staff:working_days")
        return render(request, CONFIRM, {"title": _("Is this right?"), "form": form, "yes_label": _("Yes, save the working days"),
                                         "lines": [_("Working days from %(d)s: %(days)s.") % {
                                             "d": rule.effective_from.strftime("%d-%m-%Y"), "days": calendar.describe(rule)},
                                             _("Days before %(d)s keep the old rule.") % {"d": rule.effective_from.strftime("%d-%m-%Y")}]})


# --- Data tools: add many staff from a file --------------------------------------------------------------------------


class ImportStaff(InstitutePermissionRequiredMixin):
    permission_required = Perm.STAFF_IMPORT


class ImportStartView(ImportStaff, View):
    def _page(self, request, form):
        return render(request, "staff/import_start.html", {"form": form, "recent": StaffImport.objects.select_related("uploaded_by")[:10]})

    def get(self, request):
        importer.clear_expired()
        return self._page(request, StaffImportForm())

    def post(self, request):
        importer.clear_expired()
        form = StaffImportForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                batch = importer.create_preview(uploaded=form.cleaned_data["file"], user=request.user)
            except importer.ImportFileError as exc:
                form.add_error("file", str(exc))
            else:
                return redirect("staff:import_preview", pk=batch.pk)
        return self._page(request, form)


class ImportTemplateView(ImportStaff, View):
    def get(self, request, fmt):
        if fmt not in ("csv", "xlsx"):
            raise Http404()
        response = HttpResponse(importer.template_file(fmt),
                                content_type="text/csv; charset=utf-8" if fmt == "csv" else XLSX_CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="staff-import-template.{fmt}"'
        return response


class ImportPreviewView(ImportStaff, View):
    SHOW = 300

    def get(self, request, pk):
        importer.clear_expired()
        batch = get_object_or_404(StaffImport, pk=pk)
        rows = batch.rows
        problems = [r for r in rows if r["errors"]] + [r for r in rows if r["warnings"] and not r["errors"]]
        ok = [r for r in rows if not r["errors"] and not r["warnings"]]
        shown = (problems + ok)[: self.SHOW]
        return render(request, "staff/import_preview.html", {
            "batch": batch, "shown": shown, "hidden_count": max(len(rows) - self.SHOW, 0),
            "ok_count": batch.row_count - batch.error_count,
            "expired": batch.state == StaffImport.State.PREVIEW and importer.is_expired(batch)})


class ImportConfirmView(ImportStaff, View):
    def post(self, request, pk):
        batch = get_object_or_404(StaffImport, pk=pk)
        try:
            count = importer.save_import(request=request, batch=batch)
        except importer.ImportNotAllowed as exc:
            messages.error(request, str(exc))
            return redirect("staff:import_preview", pk=pk)
        messages.success(request, _("%(count)s staff from %(file)s were saved.") % {"count": count, "file": batch.file_name})
        return redirect("staff:list")


class ImportCancelView(ImportStaff, View):
    def post(self, request, pk):
        importer.cancel_import(request=request, batch=get_object_or_404(StaffImport, pk=pk))
        messages.info(request, _("Cancelled. Nothing was saved."))
        return redirect("staff:import")


class ImportReportView(ImportStaff, View):
    def get(self, request, pk):
        batch = get_object_or_404(StaffImport, pk=pk)
        if not batch.rows:
            raise Http404(_("This file's lines are no longer kept."))
        response = HttpResponse(importer.error_report(batch), content_type=XLSX_CONTENT_TYPE)
        base = batch.file_name.rsplit(".", 1)[0][:80] or "import"
        response["Content-Disposition"] = f'attachment; filename="{base}-checked.xlsx"'
        return response
