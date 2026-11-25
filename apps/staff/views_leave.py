"""Leave pages: the leave list, add / approve / refuse / cancel, and (Data tools) kinds of leave, leave year, opening balances."""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.core import same_person
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm

from . import leave as rules
from .forms import LeaveForm, LeaveTypeForm, LeaveYearForm, ReasonForm
from .models import Department, Leave, LeaveEntry, LeaveType, LeaveYear

CONFIRM = "scholarships/confirm.html"
D = "%d-%m-%Y"


def _when(leave):
    if leave.start == leave.end:
        words = leave.start.strftime(D)
        return f"{words} ({leave.get_half_display()})" if leave.half else words
    return _("%(a)s to %(b)s") % {"a": leave.start.strftime(D), "b": leave.end.strftime(D)}


class LeaveListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_VIEW

    def get(self, request):
        q = " ".join(request.GET.get("q", "").split())[:100]
        status = request.GET.get("status", Leave.Status.WAITING)
        kind = request.GET.get("kind", "")
        department = request.GET.get("department", "")
        year = rules.current_year()
        leaves = Leave.objects.select_related("staff", "staff__department", "leave_type")
        if year is not None:
            leaves = leaves.filter(leave_year=year)
        if status in Leave.Status.values:
            leaves = leaves.filter(status=status)
        if kind.isdigit():
            leaves = leaves.filter(leave_type_id=int(kind))
        if department.isdigit():
            leaves = leaves.filter(staff__department_id=int(department))
        if q:
            leaves = leaves.filter(Q(staff__full_name__icontains=q) | Q(staff__staff_number__icontains=q))
        leaves = list(leaves.order_by("start", "staff__full_name") if status == Leave.Status.WAITING else leaves)
        for item in leaves:
            item.when = _when(item)
        return live_list(request, "staff/leave_list.html", "staff/_leave_results.html", {
            "leaves": leaves, "q": q, "status": status, "kind": kind, "department": department, "year": year,
            "statuses": Leave.Status.choices, "kinds": LeaveType.objects.all(), "departments": Department.objects.all(),
            "can_add": request.tenant.can(Perm.STAFF_LEAVE_ENTER), "can_decide": request.tenant.can(Perm.STAFF_LEAVE_APPROVE)},
            found=ngettext("%(n)s leave found", "%(n)s leaves found", len(leaves)) % {"n": len(leaves)},
            nothing_yet=not (Leave.objects.filter(leave_year=year) if year else Leave.objects).exists())


class LeaveAddView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_LEAVE_ENTER

    def _page(self, request, form, warnings=()):
        year = rules.current_year()
        intro = [_("Holidays and weekly days off inside the leave are not counted. The head or the chairman approves it afterwards.")]
        if year:
            intro.append(_("Leave year: %(y)s.") % {"y": year})
        return render(request, "form_page.html", {
            "form": form, "title": _("Add leave"), "back_url": reverse("staff:leave_list"), "submit": _("Check"),
            "intro": intro, "warnings": warnings})

    def get(self, request):
        initial = {"start": timezone.localdate()}
        if request.GET.get("staff", "").isdigit():
            initial["staff"] = request.GET["staff"]
        form = LeaveForm(initial=initial)
        warnings = [] if rules.current_year() else [_("The leave year is not set up yet. The head sets it up on Setup → Leave year.")]
        return self._page(request, form, warnings)

    def post(self, request):
        form = LeaveForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form)
        d = form.cleaned_data
        days, problems, notes = rules.check_leave(d["staff"], d["leave_type"], d["start"], d["end"], d["half"])
        if problems:
            for p in problems:
                form.add_error(None, p)
            return self._page(request, form)
        if step == "save":
            try:
                item = rules.add_leave(request=request, staff=d["staff"], leave_type=d["leave_type"], start=d["start"],
                                       end=d["end"], half=d["half"], reason=d["reason"])
            except rules.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form)
            messages.success(request, _("The leave was added. It is waiting for approval."))
            return redirect(item)
        when = Leave(start=d["start"], end=d["end"], half=d["half"])
        lines = [_("%(name)s: %(kind)s") % {"name": d["staff"].full_name, "kind": d["leave_type"].name},
                 _("When: %(w)s") % {"w": _when(when)},
                 _("Leave days: %(n)s (holidays and weekly days off are not counted)") % {"n": rules.days_text(days)}]
        if d["reason"]:
            lines.append(_("Reason: %(r)s") % {"r": d["reason"]})
        return render(request, CONFIRM, {"title": _("Is this right?"), "form": form, "lines": lines + notes,
                                         "yes_label": _("Yes, add the leave")})


class LeaveDetailView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_VIEW

    def get(self, request, pk):
        item = get_object_or_404(Leave.objects.select_related("staff", "leave_type", "leave_year", "entered_by", "decided_by",
                                                              "cancelled_by"), pk=pk)
        item.when = _when(item)
        can_decide = request.tenant.can(Perm.STAFF_LEAVE_APPROVE)
        line = next((b for b in rules.staff_balances(item.staff, item.leave_year) if b["type"].pk == item.leave_type_id), None)
        return render(request, "staff/leave_detail.html", {
            "item": item, "balance": line, "days": rules.days_text(item.days),
            "can_decide": can_decide and item.status == Leave.Status.WAITING,
            "decide_refusal": (rules.decision_refusal(request.user, item, on_purpose=True)
                               if can_decide and item.status == Leave.Status.WAITING else None),
            "can_cancel": request.tenant.can(Perm.STAFF_LEAVE_ENTER) and rules.cancel_refusal(item) is None})


class Decide(InstitutePermissionRequiredMixin):
    permission_required = Perm.STAFF_LEAVE_APPROVE

    def _leave(self, pk):
        item = get_object_or_404(Leave.objects.select_related("staff", "leave_type", "leave_year"), pk=pk)
        item.when = _when(item)
        return item


class LeaveApproveView(Decide, View):
    def _page(self, request, item, error=""):
        who = rules.own_leave(request.user, item)
        line = next((b for b in rules.staff_balances(item.staff, item.leave_year) if b["type"].pk == item.leave_type_id), None)
        return render(request, "staff/leave_decide.html", {
            "item": item, "days": rules.days_text(item.days), "balance": line, "error": error,
            "refusal": rules.decision_refusal(request.user, item, on_purpose=True), "not_linked": who == rules.NOT_LINKED,
            "on_purpose_box": who == rules.OWN and same_person.may_go_past(request.user)})

    def get(self, request, pk):
        return self._page(request, self._leave(pk))

    def post(self, request, pk):
        item = self._leave(pk)
        try:
            rules.approve(request=request, leave=item, not_own_confirmed=request.POST.get("not_own") == "1",
                          on_purpose=same_person.ticked(request))
        except rules.NotAllowed as exc:
            return self._page(request, item, str(exc))
        messages.success(request, _("The leave was approved. Attendance shows it as leave."))
        return redirect(item)


def _reason_page(request, form, item, title, submit, danger=False):
    return render(request, "form_page.html", {
        "form": form, "title": title, "back_url": item.get_absolute_url(), "submit": submit, "danger": danger,
        "intro": [_("%(name)s: %(kind)s, %(when)s (%(n)s days)") % {
            "name": item.staff.full_name, "kind": item.leave_type.name, "when": item.when, "n": rules.days_text(item.days)}]})


class LeaveRefuseView(Decide, View):
    def _form(self, request, item, data=None):
        form = ReasonForm(data)
        if rules.own_leave(request.user, item) == rules.OWN and same_person.may_go_past(request.user):
            form.fields[same_person.FIELD] = same_person.field()  # full access mode (apps/core/same_person.py)
        return form

    def get(self, request, pk):
        item = self._leave(pk)
        refusal = rules.decision_refusal(request.user, item, on_purpose=True)
        if refusal:
            messages.error(request, refusal)
            return redirect(item)
        return _reason_page(request, self._form(request, item), item, _("Refuse the leave"), _("Refuse the leave"), danger=True)

    def post(self, request, pk):
        item = self._leave(pk)
        form = self._form(request, item, request.POST)
        if form.is_valid():
            try:
                rules.refuse(request=request, leave=item, note=form.cleaned_data["reason"],
                             on_purpose=form.cleaned_data.get(same_person.FIELD, False))
            except rules.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The leave was refused."))
                return redirect(item)
        return _reason_page(request, form, item, _("Refuse the leave"), _("Refuse the leave"), danger=True)


class LeaveCancelView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STAFF_LEAVE_ENTER

    def _leave(self, pk):
        item = get_object_or_404(Leave.objects.select_related("staff", "leave_type"), pk=pk)
        item.when = _when(item)
        return item

    def _page(self, request, form, item):
        return _reason_page(request, form, item, _("Cancel the leave"), _("Cancel the leave"), danger=True)

    def get(self, request, pk):
        item = self._leave(pk)
        refusal = rules.cancel_refusal(item)
        if refusal:
            messages.error(request, refusal)
            return redirect(item)
        return self._page(request, ReasonForm(), item)

    def post(self, request, pk):
        item = self._leave(pk)
        form = ReasonForm(request.POST)
        if form.is_valid():
            try:
                rules.cancel(request=request, leave=item, reason=form.cleaned_data["reason"])
            except rules.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The leave was cancelled."))
                return redirect(item)
        return self._page(request, form, item)


# --- Data tools ------------------------------------------------------------------------------------------------------


class Setup(InstitutePermissionRequiredMixin):
    permission_required = Perm.STAFF_SETUP


class LeaveKindsView(Setup, View):
    def get(self, request):
        return render(request, "staff/leave_kinds.html", {"kinds": LeaveType.objects.all(), "year": rules.current_year()})

    def post(self, request):
        if request.POST.get("step") == "usual_check":
            return render(request, "confirm.html", {
                "title": _("Add the usual kinds of leave?"),
                "lines": [_("Casual leave 12 days, earned leave 15 days (permanent staff, at most 45 carried forward), "
                            "medical leave 10 days (at most 30 carried forward), maternity leave (at most 182 days for one leave), "
                            "leave without pay."),
                          _("You can change each one afterwards. Maternity leave: the CA or a lawyer must confirm the current rules.")],
                "yes_label": _("Yes, add them"), "back_url": reverse("staff:leave_kinds"), "extra_hidden": {"step": "usual_save"}})
        if request.POST.get("step") == "usual_save":
            added = rules.add_usual_kinds(request=request)
            messages.success(request, _("%(n)s kinds of leave were added.") % {"n": len(added)})
        return redirect("staff:leave_kinds")


class LeaveKindEditView(Setup, View):
    def _page(self, request, form, item):
        return render(request, "form_page.html", {
            "form": form, "title": _("Change: %(k)s") % {"k": item} if item else _("Add a kind of leave"),
            "back_url": reverse("staff:leave_kinds"), "submit": _("Save"),
            "intro": [_("A change to the days a year applies from the next leave year. Balances already given are not changed.")]})

    def get(self, request, pk=None):
        item = get_object_or_404(LeaveType, pk=pk) if pk else None
        return self._page(request, LeaveTypeForm(instance=item), item)

    def post(self, request, pk=None):
        item = get_object_or_404(LeaveType, pk=pk) if pk else None
        form = LeaveTypeForm(request.POST, instance=item)
        if form.is_valid():
            saved = form.save()
            from apps.core import audit

            audit.record("leave_kind_saved", request=request, target=saved, changes={"fields": list(form.changed_data)})
            messages.success(request, _("Saved."))
            return redirect("staff:leave_kinds")
        return self._page(request, form, item)


class LeaveYearView(Setup, View):
    def _page(self, request, form=None, error=""):
        plan = rules.next_year_plan()
        return render(request, "staff/leave_year.html", {
            "year": rules.current_year(), "plan": plan, "form": form or LeaveYearForm(initial={"start": timezone.localdate().replace(month=1, day=1)}),
            "error": error, "years": LeaveYear.objects.all(), "kinds_count": LeaveType.objects.filter(is_active=True).count()})

    def get(self, request):
        return self._page(request)

    def post(self, request):
        step = request.POST.get("step", "")
        if step.startswith("first"):
            form = LeaveYearForm(request.POST)
            if not form.is_valid() or step == "edit":
                return self._page(request, form)
            start = form.cleaned_data["start"]
            if step == "first_save":
                try:
                    rules.set_up_first_year(request=request, start=start)
                except rules.NotAllowed as exc:
                    return self._page(request, form, str(exc))
                messages.success(request, _("The leave year was set up. Now type each person's opening balances."))
                return redirect("staff:leave_opening")
            return render(request, "confirm.html", {
                "title": _("Set up the leave year %(a)s to %(b)s?") % {"a": start.strftime(D), "b": rules.year_end(start).strftime(D)},
                "lines": [_("No days are given now. Afterwards, type the days each person has left on “Opening leave balances”."),
                          _("Every later leave year starts on the same date, with “Start the new leave year”.")],
                "yes_label": _("Yes, set it up"), "back_url": reverse("staff:leave_year"),
                "extra_hidden": {"step": "first_save", "start": start.strftime(D)}})
        if step == "next_save":
            try:
                new = rules.start_next_year(request=request)
            except rules.NotAllowed as exc:
                return self._page(request, error=str(exc))
            messages.success(request, _("The leave year %(y)s was started.") % {"y": new})
            return redirect("staff:leave_year")
        return redirect("staff:leave_year")


class OpeningBalancesView(Setup, View):
    def _setup(self, request, data):
        year = rules.current_year()
        kinds = list(LeaveType.objects.filter(is_active=True, days_per_year__isnull=False))
        value = data.get("kind", "")
        kind = next((k for k in kinds if str(k.pk) == value), kinds[0] if kinds else None)
        return year, kinds, kind

    def _page(self, request, year, kinds, kind, typed=None, errors=()):
        lines = rules.opening_lines(kind, year) if kind and year else []
        for line in lines:
            line["typed"] = (typed or {}).get(line["staff"].pk, rules.days_text(line["left"]))
        return render(request, "staff/leave_opening.html", {
            "year": year, "kinds": kinds, "kind": kind, "lines": lines, "errors": errors})

    def get(self, request):
        return self._page(request, *self._setup(request, request.GET))

    def post(self, request):
        year, kinds, kind = self._setup(request, request.POST)
        if year is None or kind is None:
            return redirect("staff:leave_opening")
        typed, errors, changes = {}, [], []
        lines = {line["staff"].pk: line for line in rules.opening_lines(kind, year)}
        for key, value in request.POST.items():
            if not (key.startswith("days_") and key[5:].isdigit() and int(key[5:]) in lines):
                continue
            line = lines[int(key[5:])]
            typed[line["staff"].pk] = value.strip()
            try:
                new = Decimal(value.strip() or "0")
            except InvalidOperation:
                new = None
            if new is None or new < 0 or new * 2 != int(new * 2) or new > 999:
                errors.append(_("%(name)s: write whole or half days, for example 12 or 7.5.") % {"name": line["staff"].full_name})
                continue
            if new != line["left"]:
                changes.append({"staff": line["staff"], "old": line["left"], "new": new})
        step = request.POST.get("step")
        if errors or step == "edit":
            return self._page(request, year, kinds, kind, typed, errors)
        if not changes:
            messages.info(request, _("Nothing was changed."))
            return redirect(f"{reverse('staff:leave_opening')}?kind={kind.pk}")
        if step == "save":
            try:
                rules.set_opening_balances(request=request, leave_type=kind, year=year, changes=changes)
            except rules.NotAllowed as exc:
                return self._page(request, year, kinds, kind, typed, [str(exc)])
            messages.success(request, _("%(n)s balances were saved.") % {"n": len(changes)})
            return redirect(f"{reverse('staff:leave_opening')}?kind={kind.pk}")
        for c in changes:
            c["old_text"], c["new_text"] = rules.days_text(c["old"]), rules.days_text(c["new"])
        return render(request, "staff/leave_opening_check.html", {
            "year": year, "kind": kind, "changes": changes, "typed": typed})


def staff_leave_tab(request, staff):
    """The Leave tab of a staff member's page."""
    year = rules.current_year()
    leaves = list(staff.leaves.select_related("leave_type").filter(leave_year=year)) if year else []
    for item in leaves:
        item.when = _when(item)
    entries = (LeaveEntry.objects.filter(staff=staff, leave_year=year).select_related("leave_type", "created_by")
               .exclude(kind__in=[LeaveEntry.Kind.TAKEN, LeaveEntry.Kind.RETURNED]) if year else [])
    return {"leave_year": year, "balances": rules.staff_balances(staff, year), "leaves": leaves, "entries": entries,
            "can_add_leave": request.tenant.can(Perm.STAFF_LEAVE_ENTER) and staff.is_working}

