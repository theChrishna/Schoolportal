"""Fees of one student (Fees tab, statement, concessions, cancelling or adding instalments), late fines and the fees due list."""

from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.academics.models import AcademicYear, SchoolClass, Section
from apps.academics.services import current_year
from apps.core.exports import XLSX_CONTENT_TYPE, to_xlsx
from apps.core.fields import DateDMYField
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm
from apps.core.templatetags.display import inr
from apps.core.onboarding import basics_missing
from apps.students.models import Student
from apps.students.status import StudentStatus

from . import accounts
from .forms import ConcessionForm, LateFineRuleForm, NoteForm, ReasonForm
from .models import Charge, Concession, LateFineRule
from . import agreements
from .services import NotAllowed


def _date(value):
    try:
        return DateDMYField(required=False).clean(value)
    except ValidationError:
        return None


def _year_for(request, student=None):
    value = request.GET.get("year") or request.POST.get("year")
    if value and str(value).isdigit():
        year = AcademicYear.objects.filter(pk=value).first()
        if year:
            return year
    return current_year()


def _tab_url(student, year=None):
    query = {"tab": "fees"}
    if year:
        query["year"] = year.pk
    return f"{reverse('students:detail', args=[student.pk])}?{urlencode(query)}"


def tab_context(request, student):
    year = _year_for(request, student)
    years = list(AcademicYear.objects.filter(pk__in=Charge.objects.filter(student=student).values("year"))
                 | AcademicYear.objects.filter(is_current=True))
    ctx = {"fee_year": year, "fee_years": sorted(set(years), key=lambda y: y.name, reverse=True)}
    if year is None:
        return ctx
    can_approve = request.tenant.can(Perm.FEES_APPROVE)
    future = []
    if student.status == StudentStatus.LEFT and can_approve:
        future = accounts.cancellable(student, year, after=accounts.leaving_date(student))
    ctx.update({
        "fee_summary": accounts.summary(student, year), "fee_lines": accounts.lines(student, year),
        "fee_entries": accounts.entries(student, year),
        "concessions": Concession.objects.filter(student=student, year=year).select_related("head", "asked_by", "decided_by"),
        "can_ask_concession": request.tenant.can(Perm.FEES_CONCESSION_ASK) and not year.is_closed,
        "can_approve_fees": can_approve and not year.is_closed,
        "missed": accounts.missed_instalments(student, year) if can_approve else [],
        "future_after_leaving": future,
        "has_scholarship": student.scholarship_applications.filter(academic_year=year).exists(),
        "fee_receipts": _receipts(request, student),
        "student_extra": _extra(student),
        "fee_refunds": student.refunds.all() if request.tenant.can(Perm.FEES_REFUND_ASK) else [],
        "all_receipts": request.tenant.can(Perm.FINANCE_COLLECTIONS_ALL),
    })
    from .agreement_views import tab_context as agreement_context

    ctx.update(agreement_context(request, student, year))
    return ctx


def _extra(student):
    from apps.finance.services import extra_total

    return extra_total(student)


def _receipts(request, student):
    """Receipts of the student; the cashier sees only their own (all years: payments are not per year)."""
    from apps.finance.models import Receipt

    receipts = Receipt.objects.filter(payment__student=student).select_related("payment")
    if not request.tenant.can(Perm.FINANCE_COLLECTIONS_ALL):
        receipts = receipts.filter(payment__collected_by=request.user)
    return receipts.order_by("-issued_at")


class StudentFeesMixin(InstitutePermissionRequiredMixin):
    def student_and_year(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        year = _year_for(request, student)
        if year is None:
            messages.error(request, _("There is no current academic year yet."))
        return student, year


# --- Statement (print) ---------------------------------------------------------------------------------------------


class StatementView(StudentFeesMixin, View):
    permission_required = Perm.FEES_VIEW

    def get(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        from apps.finance.models import Receipt

        return render(request, "fees/statement.html", {
            "student": student, "year": year, "summary": accounts.summary(student, year),
            "receipts": Receipt.objects.filter(payment__student=student, payment__allocations__charge__year=year)
                                       .select_related("payment").distinct().order_by("issued_at"),
            "lines": accounts.lines(student, year), "today": timezone.localdate(),
            "class_name": (student.enrolments.filter(year=year, ended_at__isnull=True).select_related("school_class", "section")
                           .first()),
        })


# --- Concessions ---------------------------------------------------------------------------------------------------


class ConcessionAskView(StudentFeesMixin, View):
    permission_required = Perm.FEES_CONCESSION_ASK

    def _page(self, request, form, student, year):
        return render(request, "form_page.html", {
            "form": form, "back_url": _tab_url(student, year), "submit": _("Check"),
            "title": _("Ask for a concession: %(name)s, %(year)s") % {"name": student.full_name, "year": year.name},
            "intro": [_("The chairman or head approves it. Until then the fee does not change."),
                      _("RTE waives the whole fee, so share and amount are not needed for it.")],
            "extra_hidden": {"year": year.pk},
        })

    def get(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        return self._page(request, ConcessionForm(), student, year)

    def post(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        form = ConcessionForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, student, year)
        d = form.cleaned_data
        if step == "save":
            accounts.ask_concession(request=request, student=student, year=year, kind=d["kind"], head=d["head"],
                                    percent=d["percent"], amount=d["amount"], reason=d["reason"])
            messages.success(request, _("The concession is waiting for approval by the chairman or head."))
            return redirect(_tab_url(student, year))
        preview = Concession(kind=d["kind"], head=d["head"], percent=d["percent"], amount=d["amount"])
        return render(request, "scholarships/confirm.html", {
            "title": _("Is this right?"), "form": form, "extra_hidden": {"year": year.pk},
            "yes_label": _("Yes, ask for this concession"),
            "lines": [_("%(name)s (%(number)s), %(year)s") % {"name": student.full_name, "number": student.admission_number,
                                                             "year": year.name},
                      _("%(kind)s: %(what)s") % {"kind": preview.get_kind_display(), "what": preview.what},
                      _("Why: %(reason)s") % {"reason": d["reason"]}]})


class ConcessionListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_DUE_LIST

    def get(self, request):
        year = _year_for(request)
        qs = Concession.objects.select_related("student", "head", "asked_by", "decided_by")
        if year:
            qs = qs.filter(year=year)
        waiting = list(qs.filter(status=Concession.Status.ASKED).order_by("asked_at"))
        return live_list(request, "fees/concessions.html", "fees/_concessions_results.html", {
            "waiting": waiting, "others": qs.exclude(status=Concession.Status.ASKED)[:500], "year": year,
            "years": AcademicYear.objects.all(), "can_approve": request.tenant.can(Perm.FEES_APPROVE),
            "agreed_waiting": agreements.waiting_count(year)},
            found=ngettext("%(n)s concession waiting for approval", "%(n)s concessions waiting for approval", len(waiting))
            % {"n": len(waiting)},
            heading=_("Concessions %(year)s") % {"year": year.name} if year else _("Concessions"),
            nothing_yet=not qs.exists())


class ConcessionDecideView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_APPROVE

    def _page(self, request, concession, form):
        return render(request, "fees/concession_decide.html", {"c": concession, "form": form,
                                                               "summary": accounts.summary(concession.student, concession.year)})

    def get(self, request, pk):
        concession = get_object_or_404(Concession.objects.select_related("student", "year", "head", "asked_by"), pk=pk)
        return self._page(request, concession, NoteForm())

    def post(self, request, pk):
        concession = get_object_or_404(Concession.objects.select_related("student", "year", "head"), pk=pk)
        form = NoteForm(request.POST)
        if form.is_valid():
            approve = request.POST.get("decision") == "approve"
            try:
                added = accounts.decide_concession(request=request, concession=concession, approve=approve,
                                                   note=form.cleaned_data["note"])
            except NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                if approve:
                    messages.success(request, _("Approved. %(count)s concession entries were added to the fees.") % {"count": added})
                else:
                    messages.success(request, _("The concession was refused."))
                return redirect(_tab_url(concession.student, concession.year))
        return self._page(request, concession, form)


class ConcessionEndView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_APPROVE

    def _page(self, request, concession, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": _tab_url(concession.student, concession.year), "danger": True,
            "submit": _("Yes, end the concession"),
            "title": _("End the concession: %(name)s") % {"name": concession.student.full_name},
            "intro": [_("%(kind)s: %(what)s") % {"kind": concession.get_kind_display(), "what": concession.what},
                      _("The concession entries are taken off again, so the full fee is owed. Nothing is deleted; "
                        "the history keeps both.")]})

    def get(self, request, pk):
        return self._page(request, get_object_or_404(Concession, pk=pk), ReasonForm())

    def post(self, request, pk):
        concession = get_object_or_404(Concession.objects.select_related("student", "year"), pk=pk)
        form = ReasonForm(request.POST)
        if form.is_valid():
            try:
                accounts.end_concession(request=request, concession=concession, note=form.cleaned_data["reason"])
            except NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The concession was ended."))
                return redirect(_tab_url(concession.student, concession.year))
        return self._page(request, concession, form)


# --- Cancelling instalments (also when a student leaves) and adding a missed one -----------------------------------


class CancelView(StudentFeesMixin, View):
    permission_required = Perm.FEES_APPROVE

    def _lines(self, request, student, year):
        leaving = request.GET.get("leaving") or request.POST.get("leaving")
        after = accounts.leaving_date(student) if leaving else None
        rows = accounts.cancellable(student, year, after=after)
        for row in rows:
            row["key"] = accounts.line_key(row)
        return rows, after

    def get(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        rows, after = self._lines(request, student, year)
        return render(request, "fees/cancel.html", {"student": student, "year": year, "rows": rows, "after": after,
                                                    "chosen": {r["key"] for r in rows} if after else set(),
                                                    "form": ReasonForm()})

    def post(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        rows, after = self._lines(request, student, year)
        keys = set(request.POST.getlist("line"))
        chosen = [r for r in rows if r["key"] in keys]
        form = ReasonForm(request.POST)
        step = request.POST.get("step")
        if not chosen:
            form.add_error(None, _("Tick at least one instalment."))
        if step == "edit" or not form.is_valid():
            return render(request, "fees/cancel.html", {"student": student, "year": year, "rows": rows, "after": after,
                                                        "chosen": keys, "form": form})
        if step == "save":
            taken = accounts.cancel_lines(request=request, student=student, year=year, chosen=chosen,
                                          reason=form.cleaned_data["reason"])
            messages.success(request, _("%(count)s instalments were cancelled (%(total)s).") % {"count": len(chosen), "total": inr(taken)})
            return redirect(_tab_url(student, year))
        return render(request, "fees/cancel_check.html", {
            "student": student, "year": year, "chosen": chosen, "after": after, "form": form,
            "total": sum((r["net"] for r in chosen), Decimal(0)),
            "paid": sum((r["paid"] for r in chosen), Decimal(0))})


class AddMissedView(StudentFeesMixin, View):
    permission_required = Perm.FEES_APPROVE

    def get(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        return render(request, "fees/add_missed.html", {"student": student, "year": year, "form": ReasonForm(),
                                                        "rows": accounts.missed_instalments(student, year), "chosen": set()})

    def post(self, request, pk):
        student, year = self.student_and_year(request, pk)
        if year is None:
            return redirect("students:detail", pk=student.pk)
        rows = accounts.missed_instalments(student, year)
        keys = set(request.POST.getlist("line"))
        chosen = [r for r in rows if r["key"] in keys]
        form = ReasonForm(request.POST)
        step = request.POST.get("step")
        if not chosen:
            form.add_error(None, _("Tick at least one instalment."))
        if step == "edit" or not form.is_valid():
            return render(request, "fees/add_missed.html", {"student": student, "year": year, "form": form,
                                                            "rows": rows, "chosen": keys})
        if step == "save":
            accounts.add_missed(request=request, student=student, year=year, chosen=chosen, reason=form.cleaned_data["reason"])
            messages.success(request, _("%(count)s instalments were added.") % {"count": len(chosen)})
            return redirect(_tab_url(student, year))
        return render(request, "fees/add_missed_check.html", {
            "student": student, "year": year, "chosen": chosen, "form": form,
            "total": sum((r["amount"] for r in chosen), Decimal(0)), "joined": student.admission_date})


# --- Late fines --------------------------------------------------------------------------------------------------------


class LateFineRuleView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_SETUP

    def _page(self, request, form, year):
        return render(request, "form_page.html", {
            "form": form, "back_url": f"{reverse('fees:setup')}?year={year.pk}", "submit": _("Save the late fine rule"),
            "title": _("Late fine for %(year)s") % {"year": year.name},
            "intro": [_("A fixed fine for each instalment not paid in time, after the days allowed, up to a limit for "
                        "each student. Fines are only suggested: a person always looks at them and confirms them.")]})

    def get(self, request, year):
        year = get_object_or_404(AcademicYear, pk=year)
        return self._page(request, LateFineRuleForm(instance=LateFineRule.objects.filter(year=year).first()), year)

    def post(self, request, year):
        from apps.core import audit

        year = get_object_or_404(AcademicYear, pk=year)
        form = LateFineRuleForm(request.POST, instance=LateFineRule.objects.filter(year=year).first() or LateFineRule(year=year))
        if form.is_valid():
            rule = form.save()
            audit.record("late_fine_rule_saved", request=request, target=rule,
                         changes={"year": year.name, "amount": str(rule.amount), "cap": str(rule.cap), "days": rule.grace_days})
            messages.success(request, _("The late fine rule was saved."))
            return redirect(f"{reverse('fees:setup')}?year={year.pk}")
        return self._page(request, form, year)


class LateFinesView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_APPROVE

    def get(self, request):
        year = _year_for(request)
        rule, rows = accounts.late_fine_suggestions(year) if year else (None, [])
        return render(request, "fees/late_fines.html", {"year": year, "rule": rule, "rows": rows,
                                                        "chosen": {r["key"] for r in rows}})

    def post(self, request):
        year = _year_for(request)
        rule, rows = accounts.late_fine_suggestions(year)
        keys = set(request.POST.getlist("line"))
        chosen = [r for r in rows if r["key"] in keys]
        step = request.POST.get("step")
        if step == "edit" or not chosen:
            if not chosen:
                messages.error(request, _("Tick at least one fine."))
            return render(request, "fees/late_fines.html", {"year": year, "rule": rule, "rows": rows, "chosen": keys})
        if step == "save":
            accounts.confirm_fines(request=request, year=year, chosen=chosen)
            messages.success(request, _("%(count)s late fines were added (%(total)s).") % {
                "count": len(chosen), "total": inr(sum((r["fine"] for r in chosen), Decimal(0)))})
            return redirect("fees:late_fines")
        return render(request, "fees/late_fines_check.html", {
            "year": year, "chosen": chosen, "total": sum((r["fine"] for r in chosen), Decimal(0))})


# --- Fees due list -------------------------------------------------------------------------------------------------


class DueListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_DUE_LIST

    def get(self, request):
        year = _year_for(request)
        if year is None:
            return live_list(request, "fees/due.html", "fees/_due_results.html", {"year": None,
                                                                                  "basics_missing": basics_missing()})
        by = _date(request.GET.get("by", "")) or timezone.localdate()
        class_id, section_id = request.GET.get("class", ""), request.GET.get("section", "")

        # The same per-line rule as the Fees tab (accounts.student_balances), so the two always agree.
        balances = accounts.student_balances(year, by=by)
        owing = [sid for sid, b in balances.items() if b["due"] > 0]
        students = (Student.objects.filter(pk__in=owing, enrolments__year=year, enrolments__ended_at__isnull=True)
                    .with_class(year).distinct())
        if class_id.isdigit():
            students = students.filter(enrolments__year=year, enrolments__ended_at__isnull=True,
                                       enrolments__school_class_id=int(class_id))
        if section_id.isdigit():
            students = students.filter(enrolments__year=year, enrolments__ended_at__isnull=True,
                                       enrolments__section_id=int(section_id))
        students = students.order_by("cur_position", "cur_class", "cur_section", "full_name")
        rows = list(students[:5000])
        for s in rows:
            b = balances[s.pk]
            s.due, s.payable, s.paid_total, s.balance = b["due"], b["payable"], b["paid"], b["balance"]
        total = sum((s.due for s in rows), Decimal(0))
        if request.GET.get("download") == "xlsx":
            headers = [_("Class"), _("Section"), _("Admission number"), _("Name"), _("Phone number"), _("Total payable"),
                       _("Paid so far"), _("Balance"), _("Owed by %(date)s") % {"date": by.strftime("%d-%m-%Y")}]
            data = [[s.cur_class or "", s.cur_section or "", s.admission_number, s.full_name, s.phone, s.payable,
                     s.paid_total, s.balance, s.due]
                    for s in rows]
            response = HttpResponse(to_xlsx([str(h) for h in headers], data, sheet_title="Fees due"),
                                    content_type=XLSX_CONTENT_TYPE)
            response["Content-Disposition"] = 'attachment; filename="fees-due.xlsx"'
            return response
        query = request.GET.copy()
        query["download"] = "xlsx"
        by_text = by.strftime("%d-%m-%Y")
        return live_list(request, "fees/due.html", "fees/_due_results.html", {
            "year": year, "years": AcademicYear.objects.all(), "rows": rows, "total": total, "by": by,
            "classes": SchoolClass.objects.filter(is_active=True),
            "sections": Section.objects.select_related("school_class"), "class_id": class_id, "section_id": section_id,
            "printing": request.GET.get("print") == "1", "download_url": f"?{query.urlencode()}",
            "class_label": SchoolClass.objects.filter(pk=class_id).first() if class_id.isdigit() else None,
        }, found=ngettext("%(n)s student owes %(t)s in all.", "%(n)s students owe %(t)s in all.", len(rows))
            % {"n": len(rows), "t": inr(total)},
            heading=_("Fees due by %(d)s") % {"d": by_text},
            nothing_yet=not Charge.objects.filter(year=year).exists())  # no fees charged at all for the year
