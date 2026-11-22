from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.views import View

from apps.academics.models import AcademicYear, SchoolClass
from apps.academics.services import current_year
from apps.core import audit
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm
from apps.core.templatetags.display import inr

from . import services
from .forms import CopyForm, CorrectRateForm, FeeHeadForm, InstalmentFormSet, PlanForm, RatesForm
from .models import Charge, FeeHead, FeeRate, InstalmentPlan, LateFineRule, OptionalFee


class SetupFees(InstitutePermissionRequiredMixin):
    permission_required = Perm.FEES_SETUP


def _year(request, value=None):
    value = value or request.GET.get("year") or request.POST.get("year")
    year = AcademicYear.objects.filter(pk=value).first() if str(value or "").isdigit() else None
    return year or current_year() or AcademicYear.objects.filter(is_closed=False).order_by("name").first()


def _setup_url(year):
    return f"{reverse('fees:setup')}?{urlencode({'year': year.pk})}" if year else reverse("fees:setup")


# --- The fee structure page (one year) -----------------------------------------------------------------


class SetupView(SetupFees, View):
    def get(self, request):
        year = _year(request)
        if year is None:
            return render(request, "fees/setup.html", {"year": None})
        heads = list(FeeHead.objects.filter(is_active=True))
        plans = list(InstalmentPlan.objects.filter(year=year).prefetch_related("instalments"))
        for plan in plans:
            plan.problems = services.plan_problems(plan)
            plan.locked = services.plan_is_locked(plan)
        rates = FeeRate.objects.filter(year=year).values("school_class_id").annotate(
            total=Sum("amount"), count=Count("id"), charged=Count("charges", filter=Q(charges__kind=Charge.Kind.FEE),
                                                                  distinct=True))
        by_class = {r["school_class_id"]: r for r in rates}
        classes = list(SchoolClass.objects.filter(is_active=True))
        for c in classes:
            c.fees = by_class.get(c.pk)
        return render(request, "fees/setup.html", {
            "year": year, "years": AcademicYear.objects.all(), "heads": FeeHead.objects.all(), "plans": plans,
            "classes": classes, "optional_heads": [h for h in heads if h.is_optional],
            "late_rule": LateFineRule.objects.filter(year=year).first(),
        })


# --- Fee heads -----------------------------------------------------------------------------------------------


class HeadEditView(SetupFees, View):
    def _page(self, request, form, head):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("fees:setup"), "submit": _("Save the fee"),
            "title": _("Change the fee “%(name)s”") % {"name": head.name} if head.pk else _("Add a kind of fee"),
            "intro": [_("A kind of fee is for every year and class, for example “Tuition fee” or “Transport fee”. "
                        "The amount for each class is set on the fee structure page.")],
        })

    def get(self, request, pk=None):
        head = get_object_or_404(FeeHead, pk=pk) if pk else FeeHead()
        return self._page(request, FeeHeadForm(instance=head), head)

    def post(self, request, pk=None):
        head = get_object_or_404(FeeHead, pk=pk) if pk else FeeHead()
        form = FeeHeadForm(request.POST, instance=head)
        if form.is_valid():
            saved = form.save()
            audit.record("fee_head_saved", request=request, target=saved, changes={"fields": form.changed_data})
            messages.success(request, _("The fee “%(name)s” was saved.") % {"name": saved.name})
            return redirect("fees:setup")
        return self._page(request, form, head)


# --- Instalment plans --------------------------------------------------------------------------------------------


class PlanCreateView(SetupFees, View):
    def _page(self, request, form, year):
        return render(request, "form_page.html", {
            "form": form, "back_url": _setup_url(year), "submit": _("Add the plan"),
            "title": _("Add an instalment plan"),
            "intro": [_("An instalment plan says when the fee of a year is paid and how much each time. "
                        "After adding it you can change every date and share.")],
        })

    def get(self, request):
        year = _year(request)
        return self._page(request, PlanForm(initial={"year": year}), year)

    def post(self, request):
        form = PlanForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            try:
                plan = services.create_plan(request=request, year=d["year"], name=d["name"].strip(), pattern=d["pattern"],
                                            first_due=d["first_due"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The plan was added. Check the dates and shares below."))
                return redirect("fees:plan", pk=plan.pk)
        return self._page(request, form, _year(request))


class PlanEditView(SetupFees, View):
    def _page(self, request, plan, formset):
        return render(request, "fees/plan_edit.html", {"plan": plan, "formset": formset,
                                                       "locked": services.plan_is_locked(plan)})

    def get(self, request, pk):
        plan = get_object_or_404(InstalmentPlan, pk=pk)
        return self._page(request, plan, InstalmentFormSet(queryset=plan.instalments.all()))

    def post(self, request, pk):
        plan = get_object_or_404(InstalmentPlan, pk=pk)
        if services.plan_is_locked(plan):
            messages.error(request, _("Fees have already been charged with this plan, so it cannot be changed."))
            return redirect("fees:plan", pk=plan.pk)
        formset = InstalmentFormSet(request.POST, queryset=plan.instalments.all())
        if formset.is_valid():
            with transaction.atomic():
                for form in formset.deleted_forms:
                    if form.instance.pk:
                        form.instance.delete()
                kept = sorted((f for f in formset.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")),
                              key=lambda f: f.cleaned_data["due_date"])
                # Number them again in date order (two passes, so the unique numbers never clash).
                for offset, form in enumerate(kept, start=1000):
                    obj = form.save(commit=False)
                    obj.plan, obj.number = plan, offset
                    obj.save()
                for number, form in enumerate(kept, start=1):
                    form.instance.number = number
                    form.instance.save(update_fields=["number"])
            audit.record("instalment_plan_changed", request=request, target=plan, changes={"instalments": len(kept)})
            messages.success(request, _("The plan was saved."))
            return redirect(_setup_url(plan.year))
        return self._page(request, plan, formset)


# --- Fee rates of one class -----------------------------------------------------------------------------------


class RatesView(SetupFees, View):
    def _context(self, year, school_class, data=None):
        heads = list(FeeHead.objects.filter(is_active=True))
        rates = {r.head_id: r for r in FeeRate.objects.filter(year=year, school_class=school_class).select_related("plan")}
        plans = InstalmentPlan.objects.filter(year=year)
        form = RatesForm(data, heads=heads, plans=plans, rates=rates)
        return {"form": form, "year": year, "school_class": school_class, "has_plans": plans.exists()}

    def get(self, request, year, school_class):
        year, school_class = get_object_or_404(AcademicYear, pk=year), get_object_or_404(SchoolClass, pk=school_class)
        return render(request, "fees/rates.html", self._context(year, school_class))

    def post(self, request, year, school_class):
        year, school_class = get_object_or_404(AcademicYear, pk=year), get_object_or_404(SchoolClass, pk=school_class)
        ctx = self._context(year, school_class, request.POST)
        form = ctx["form"]
        if year.is_closed:
            form.add_error(None, _("%(year)s is closed.") % {"year": year.name})
        if form.is_valid():
            changed = []
            with transaction.atomic():
                for head in form.heads:
                    rate = form.rates.get(head.pk)
                    if rate and rate.is_charged:
                        continue  # locked: corrected on its own page
                    amount, plan = form.cleaned_data[f"amount_{head.pk}"], form.cleaned_data[f"plan_{head.pk}"]
                    if amount and plan:
                        if rate is None:
                            FeeRate.objects.create(year=year, school_class=school_class, head=head, amount=amount, plan=plan)
                            changed.append(head.name)
                        elif (rate.amount, rate.plan_id) != (amount, plan.pk):
                            rate.amount, rate.plan = amount, plan
                            rate.save()
                            changed.append(head.name)
                    elif rate is not None:
                        rate.delete()
                        changed.append(head.name)
            audit.record("fee_rates_saved", request=request, target=school_class,
                         changes={"year": year.name, "fees": changed})
            messages.success(request, _("The fees of %(class)s for %(year)s were saved.") % {
                "class": school_class.name, "year": year.name})
            return redirect(_setup_url(year))
        return render(request, "fees/rates.html", ctx)


# --- Who takes an optional fee (Transport, Hostel) --------------------------------------------------------------


class OptionalView(SetupFees, View):
    def _students(self, year, school_class, head):
        students = list(services.students_for(year, school_class).with_class(year).order_by("cur_section", "full_name"))
        taking = set(OptionalFee.objects.filter(year=year, head=head).values_list("student_id", flat=True))
        charged = set(Charge.objects.filter(year=year, head=head, kind=Charge.Kind.FEE).values_list("student_id", flat=True))
        for s in students:
            s.takes, s.charged = s.pk in taking, s.pk in charged
        return students

    def get(self, request, year, school_class, head):
        year, school_class = get_object_or_404(AcademicYear, pk=year), get_object_or_404(SchoolClass, pk=school_class)
        head = get_object_or_404(FeeHead, pk=head, who_pays=FeeHead.Who.OPTIONAL)
        return render(request, "fees/optional.html", {"year": year, "school_class": school_class, "head": head,
                                                      "students": self._students(year, school_class, head)})

    def post(self, request, year, school_class, head):
        year, school_class = get_object_or_404(AcademicYear, pk=year), get_object_or_404(SchoolClass, pk=school_class)
        head = get_object_or_404(FeeHead, pk=head, who_pays=FeeHead.Who.OPTIONAL)
        ticked = {int(v) for v in request.POST.getlist("student") if v.isdigit()}
        added = removed = 0
        with transaction.atomic():
            for s in self._students(year, school_class, head):
                if s.pk in ticked and not s.takes:
                    OptionalFee.objects.create(student=s, year=year, head=head, added_by=request.user)
                    added += 1
                elif s.pk not in ticked and s.takes and not s.charged:
                    OptionalFee.objects.filter(student=s, year=year, head=head).delete()
                    removed += 1
        audit.record("optional_fee_takers_saved", request=request, target=head,
                     changes={"year": year.name, "class": school_class.name, "added": added, "removed": removed})
        messages.success(request, _("Saved: %(added)s added, %(removed)s taken off.") % {"added": added, "removed": removed})
        return redirect(_setup_url(year))


# --- Create the fee charges ----------------------------------------------------------------------------------------


class ChargeView(SetupFees, View):
    def get(self, request):
        year = _year(request)
        classes = list(SchoolClass.objects.filter(is_active=True))
        return render(request, "fees/charge.html", {"year": year, "years": services.open_years(), "classes": classes,
                                                    "selected": request.GET.get("school_class", "")})

    def post(self, request):
        year = _year(request)
        school_class = get_object_or_404(SchoolClass, pk=request.POST.get("school_class") or 0)
        summary, errors = services.plan_charges(year=year, school_class=school_class)
        if request.POST.get("step") == "save" and not errors:
            summary = services.create_charges(request=request, year=year, school_class=school_class)
            messages.success(request, _("%(count)s fee entries were created for %(students)s students of %(class)s "
                                        "(%(total)s in all).") % {
                "count": summary["count"], "students": summary["students"], "class": school_class.name,
                "total": inr(summary["total"])})
            return redirect(_setup_url(year))
        return render(request, "fees/charge_check.html", {"summary": summary, "errors": errors, "year": year,
                                                          "school_class": school_class})


# --- Correct the fee of a class (after charges exist) ------------------------------------------------------------


class CorrectView(SetupFees, View):
    def _form_page(self, request, form, rate):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("fees:rates", args=[rate.year_id, rate.school_class_id]),
            "submit": _("Check"), "title": _("Correct the fee: %(rate)s") % {"rate": rate},
            "intro": [_("Fees have already been charged for this class, so the fee is not changed directly. "
                        "Each student gets a correction entry for the difference, and the history keeps both."),
                      _("Now: %(amount)s for the whole year.") % {"amount": inr(rate.amount)}],
        })

    def get(self, request, pk):
        rate = get_object_or_404(FeeRate.objects.select_related("year", "school_class", "head"), pk=pk)
        return self._form_page(request, CorrectRateForm(initial={"amount": rate.amount}), rate)

    def post(self, request, pk):
        rate = get_object_or_404(FeeRate.objects.select_related("year", "school_class", "head", "plan"), pk=pk)
        form = CorrectRateForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._form_page(request, form, rate)
        amount, reason = form.cleaned_data["amount"], form.cleaned_data["reason"]
        if step == "save":
            rows = services.correct_rate(request=request, rate=rate, new_amount=amount, reason=reason)
            messages.success(request, _("The fee was corrected. %(count)s correction entries were added.") % {"count": len(rows)})
            return redirect(_setup_url(rate.year))
        rows = services.plan_correction(rate=rate, new_amount=amount)
        students = len({r["student_id"] for r in rows})
        total = sum((r["diff"] for r in rows), Decimal(0))
        lines = [_("%(rate)s: from %(old)s to %(new)s for the whole year.") % {"rate": rate, "old": inr(rate.amount), "new": inr(amount)},
                 _("%(students)s students get a correction entry; in all %(total)s.") % {"students": students, "total": inr(total)},
                 _("Why: %(reason)s") % {"reason": reason}]
        if any(r["has_concession"] for r in rows):
            lines.append(_("Some of these students have a concession. Check their concession after this."))
        return render(request, "scholarships/confirm.html", {
            "title": _("Is this right?"), "lines": lines, "form": form, "yes_label": _("Yes, correct the fee")})


# --- Copy last year's structure -------------------------------------------------------------------------------------


class CopyView(SetupFees, View):
    def _form_page(self, request, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("fees:setup"), "submit": _("Check"),
            "title": _("Copy last year's fee structure"),
            "intro": [_("Copies the instalment plans (dates moved to the new year) and the fee of each class. "
                        "You can change them afterwards, until fees are charged.")],
        })

    def get(self, request):
        cur = current_year()
        later = AcademicYear.objects.filter(is_closed=False, name__gt=cur.name).order_by("name").first() if cur else None
        return self._form_page(request, CopyForm(initial={"from_year": cur, "to_year": later}))

    def post(self, request):
        form = CopyForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._form_page(request, form)
        d = form.cleaned_data
        if step == "save":
            try:
                plans, rates = services.copy_structure(request=request, from_year=d["from_year"], to_year=d["to_year"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._form_page(request, form)
            messages.success(request, _("Copied %(plans)s instalment plans and %(rates)s fees to %(year)s.") % {
                "plans": plans, "rates": rates, "year": d["to_year"].name})
            return redirect(_setup_url(d["to_year"]))
        plans = InstalmentPlan.objects.filter(year=d["from_year"]).count()
        rates = FeeRate.objects.filter(year=d["from_year"]).count()
        return render(request, "scholarships/confirm.html", {
            "title": _("Is this right?"), "form": form, "yes_label": _("Yes, copy"),
            "lines": [_("From %(from)s to %(to)s: %(plans)s instalment plans and %(rates)s fees.") % {
                "from": d["from_year"].name, "to": d["to_year"].name, "plans": plans, "rates": rates},
                _("Nothing is charged to students until you use “Create the fee charges”.")]})
