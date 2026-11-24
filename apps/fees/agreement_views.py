"""Fees agreed at admission: change on the Fees tab, approve or refuse, the list for the year, and the limit (Data tools)."""

from decimal import Decimal

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.academics.models import AcademicYear
from apps.academics.services import current_year
from apps.core import audit, same_person
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm
from apps.students.models import Student

from . import agreements
from .forms import AgreedFeeForm, AgreedFeeRuleForm
from .models import AgreedFeeRule, FeeAgreement, OptionalFee
from .services import NotAllowed, joining_date
from .student_views import _tab_url

ZERO = Decimal(0)


def tab_context(request, student, year):
    """The "Admission fee agreed" part of the Fees tab."""
    if year is None:
        return {}
    shown = list(FeeAgreement.objects.filter(student=student, year=year).select_related("agreed_by", "decided_by")
                 .prefetch_related("lines__head").order_by("-agreed_at"))
    pending = next((a for a in shown if a.status == FeeAgreement.Status.WAITING), None)
    return {
        "agreement_in_force": next((a for a in shown if a.status == FeeAgreement.Status.APPROVED), None),
        "agreement_waiting": pending,
        "agreement_history": [a for a in shown if a.status in (FeeAgreement.Status.REPLACED, FeeAgreement.Status.REFUSED)],
        "can_agree_fee": (request.tenant.can(Perm.FEES_AGREE) and year.is_current and not year.is_closed and pending is None
                          and student.enrolments.filter(year=year, ended_at__isnull=True).exists()),
        "can_decide_agreement": bool(pending and request.tenant.can(Perm.FEES_APPROVE)
                                     and agreements.decision_refusal(request.user, pending, on_purpose=True) is None),
    }


# --- Change the agreed fee (Fees tab) -------------------------------------------------------------------------------


class AgreeView(InstitutePermissionRequiredMixin, View):
    """Record (or change) the agreed fee of a student for the current year. A change replaces the one in force."""

    permission_required = Perm.FEES_AGREE

    def _setup(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        year = current_year()
        enrolment = student.enrolments.filter(year=year, ended_at__isnull=True).select_related("school_class").first() if year else None
        return student, year, enrolment

    def _form(self, data, student, year, enrolment, current):
        start = {line.head_id: line.agreed for line in current.lines.all()} if current else {}
        takes = set(OptionalFee.objects.filter(student=student, year=year).values_list("head_id", flat=True))
        return AgreedFeeForm(data, year=year, school_class=enrolment.school_class, can_agree=True, ask_takes=False,
                             takes=takes, start=start,
                             initial={"reason_kind": current.reason_kind, "reason": current.reason} if current else None)

    def _page(self, request, student, year, form):
        return render(request, "fees/agree.html", {"student": student, "year": year, "back_url": _tab_url(student, year),
                                                   **agreements.fee_part(form)})

    def _refusal(self, request, student, year, enrolment):
        if year is None or enrolment is None:
            return _("The student has no class in the current academic year.")
        if year.is_closed:
            return _("%(year)s is closed.") % {"year": year.name}
        if agreements.waiting(student, year):
            return _("An agreed fee for this student is already waiting for approval. It must be decided first.")
        return None

    def get(self, request, pk):
        student, year, enrolment = self._setup(request, pk)
        refusal = self._refusal(request, student, year, enrolment)
        if refusal:
            messages.error(request, refusal)
            return redirect(_tab_url(student, year))
        current = agreements.in_force(student, year)
        return self._page(request, student, year, self._form(None, student, year, enrolment, current))

    def post(self, request, pk):
        student, year, enrolment = self._setup(request, pk)
        refusal = self._refusal(request, student, year, enrolment)
        if refusal:
            messages.error(request, refusal)
            return redirect(_tab_url(student, year))
        current = agreements.in_force(student, year)
        form = self._form(request.POST, student, year, enrolment, current)
        if not form.is_valid() or request.POST.get("step") == "edit":
            return self._page(request, student, year, form)
        lines = form.lines()
        before = {line.head_id: line.agreed for line in current.lines.all()} if current else {}
        if all(before.get(line["head"].pk, line["standard"]) == line["agreed"] for line in lines):
            form.add_error(None, _("Nothing was changed."))
            return self._page(request, student, year, form)
        d = form.cleaned_data
        if request.POST.get("step") == "save":
            try:
                agreement = agreements.record(request=request, student=student, year=year, lines=lines,
                                              reason_kind=d.get("reason_kind", ""), reason=d.get("reason", ""), replaces=current)
            except NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, student, year, form)
            messages.success(request, _("The agreed fee is waiting for approval; until then the fee in force is owed.")
                             if agreement.status == FeeAgreement.Status.WAITING else _("The agreed fee took effect."))
            return redirect(_tab_url(student, year))
        hidden = [(k, v) for k in request.POST for v in request.POST.getlist(k) if k not in ("csrfmiddlewaretoken", "step")]
        reasons = dict(FeeAgreement.Reason.choices)
        return render(request, "fees/agree_check.html", {
            "student": student, "hidden": hidden, "replaces": current,
            "reason": f"{reasons.get(d.get('reason_kind'), '')}: {d.get('reason', '')}" if d.get("reason") else "",
            **agreements.check_context(lines=lines, year=year, joined=joining_date(student, year))})


# --- Approve or refuse -----------------------------------------------------------------------------------------------


class DecideView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_APPROVE

    def _page(self, request, agreement, error=""):
        lines = [{"head": line.head, "standard": line.standard, "agreed": line.agreed, "difference": line.difference,
                  "rate": line.rate} for line in agreement.lines.select_related("head", "rate__plan")]
        ctx = agreements.check_context(lines=lines, year=agreement.year, joined=joining_date(agreement.student, agreement.year))
        return render(request, "fees/agreement_decide.html", {
            "agreement": agreement, "error": error,
            # The platform admin in full access mode sees the buttons with the tick box (apps/core/same_person.py).
            "refusal": agreements.decision_refusal(request.user, agreement, on_purpose=True),
            "on_purpose_box": agreements.own_agreement(request.user, agreement) and same_person.may_go_past(request.user),
            "back_url": _tab_url(agreement.student, agreement.year), **ctx})

    def _get(self, pk):
        return get_object_or_404(FeeAgreement.objects.select_related("student", "year", "agreed_by", "replaces"), pk=pk)

    def get(self, request, pk):
        return self._page(request, self._get(pk))

    def post(self, request, pk):
        agreement = self._get(pk)
        try:
            if request.POST.get("decision") == "approve":
                agreements.approve(request=request, agreement=agreement, on_purpose=same_person.ticked(request))
                messages.success(request, _("The agreed fee was approved and took effect."))
            else:
                agreements.refuse(request=request, agreement=agreement, note=request.POST.get("note", ""),
                                  on_purpose=same_person.ticked(request))
                messages.success(request, _("The agreed fee was refused. The fee in force does not change."))
        except NotAllowed as exc:
            return self._page(request, agreement, str(exc))
        return redirect(_tab_url(agreement.student, agreement.year))


# --- All fees agreed at admission in a year (from the Concessions page) ----------------------------------------------


class AgreedListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_DUE_LIST

    def get(self, request):
        value = request.GET.get("year", "")
        year = AcademicYear.objects.filter(pk=value).first() if value.isdigit() else current_year()
        reason = request.GET.get("reason", "")
        status = request.GET.get("status", "")
        q = " ".join(request.GET.get("q", "").split())[:100]
        qs = FeeAgreement.objects.select_related("student", "agreed_by", "decided_by").exclude(status=FeeAgreement.Status.REPLACED)
        if year:
            qs = qs.filter(year=year)
        if reason in FeeAgreement.Reason.values:
            qs = qs.filter(reason_kind=reason)
        if status in FeeAgreement.Status.values:
            qs = qs.filter(status=status)
        if q:
            qs = qs.filter(Q(student__full_name__icontains=q) | Q(student__admission_number__icontains=q))
        rows = list(qs.order_by("student__full_name"))
        in_force = [a for a in rows if a.status == FeeAgreement.Status.APPROVED]
        sums = {"less": sum((a.less for a in in_force), ZERO), "more": sum((a.more for a in in_force), ZERO)}
        waiting_n = sum(1 for a in rows if a.status == FeeAgreement.Status.WAITING)
        found = ngettext("%(n)s agreed fee in force: %(less)s less, %(more)s more", "%(n)s agreed fees in force: %(less)s less, %(more)s more",
                         len(in_force)) % {"n": len(in_force), "less": agreements._inr(sums["less"]), "more": agreements._inr(sums["more"])}
        if waiting_n:
            found += " · " + ngettext("%(n)s waiting for approval", "%(n)s waiting for approval", waiting_n) % {"n": waiting_n}
        return live_list(request, "fees/agreed_list.html", "fees/_agreed_results.html", {
            "rows": rows, "year": year, "years": AcademicYear.objects.all(), "reason": reason, "status": status, "q": q,
            "reasons": FeeAgreement.Reason.choices,
            "statuses": [(v, l) for v, l in FeeAgreement.Status.choices if v != FeeAgreement.Status.REPLACED],
            "can_approve": request.tenant.can(Perm.FEES_APPROVE)},
            found=found, heading=_("Fees agreed at admission %(year)s") % {"year": year.name} if year else _("Fees agreed at admission"))


# --- The limit (Data tools) ------------------------------------------------------------------------------------------


class RuleView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_SETUP

    def _page(self, request, form):
        return render(request, "fees/agreed_rule.html", {
            "form": form, "rules": AgreedFeeRule.objects.select_related("created_by"), "now": agreements.limit_on()})

    def get(self, request):
        return self._page(request, AgreedFeeRuleForm(initial={"effective_from": timezone.localdate()}))

    def post(self, request):
        form = AgreedFeeRuleForm(request.POST)
        if not form.is_valid():
            return self._page(request, form)
        d = form.cleaned_data
        rule = AgreedFeeRule.objects.create(effective_from=d["effective_from"], approve_up_to=d["approve_up_to"],
                                            created_by=request.user)
        audit.record("agreed_fee_rule_saved", request=request, target=rule, changes={
            "from": str(rule.effective_from), "up_to": str(rule.approve_up_to)})
        messages.success(request, _("Saved. Agreed fees made from %(d)s follow the new limit; earlier ones keep theirs.") % {
            "d": rule.effective_from.strftime("%d-%m-%Y")})
        return redirect("fees:agreed_rule")

