from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Case, DecimalField, F, Q, Sum, Value, When
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.core.exports import XLSX_CONTENT_TYPE, to_xlsx
from apps.core.live import is_live_request, live_list, suggestions
from apps.core.mixins import InstitutePermissionRequiredMixin, deny
from apps.core.roles import Perm
from apps.core.templatetags.display import inr
from apps.documents import services as document_services
from apps.documents.models import StudentDocument
from apps.students.forms import ImportUploadForm
from apps.students.importer import ImportFileError
from apps.students.search import find_students
from apps.academics.models import AcademicYear
from apps.exams.models import Exam

from . import importer, services
from .forms import (ApplicationForm, ApproveForm, DueForm, ExamByHandForm, PaymentForm, ReasonForm, RepaymentForm,
                    SchemeForm, UndertakingChooseForm, UndertakingUploadForm)
from . import conditions as cond
from .models import Application, ExamCondition, Payment, Repayment, Scheme, ScholarshipImport
from .status import PAYMENT_ALLOWED, REASON_REQUIRED, ApplicationStatus, ConditionStatus, manual_next

PAGE_SIZE = 50


class ViewScholarships(InstitutePermissionRequiredMixin):
    permission_required = Perm.SCHOLARSHIPS_VIEW


class EditScholarships(InstitutePermissionRequiredMixin):
    permission_required = Perm.SCHOLARSHIPS_EDIT


class RecordPayments(InstitutePermissionRequiredMixin):
    permission_required = Perm.SCHOLARSHIPS_RECORD_PAYOUT


def with_net_paid(queryset):
    signed = Case(
        When(payments__kind=Payment.Kind.PAYMENT, then=F("payments__amount")),
        When(payments__kind=Payment.Kind.REVERSAL, then=-F("payments__amount")),
        default=Value(0),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )
    return queryset.annotate(net=Coalesce(Sum(signed), Value(0), output_field=DecimalField(max_digits=12, decimal_places=2)))


def page(request, template, **ctx):
    return render(request, template, ctx)


# --- List ------------------------------------------------------------------------------


def filtered_applications(request):
    """The applications matching the list filters (shared by the screen, print and Excel)."""
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    scheme = request.GET.get("scheme", "")
    year = request.GET.get("year", "")
    apps = Application.objects.select_related("student", "scheme", "undertaking__current_version")
    if status in ApplicationStatus.values:
        apps = apps.filter(status=status)
    elif status in ConditionStatus.values:
        apps = apps.filter(conditions__status=status).distinct()
    if scheme.isdigit():
        apps = apps.filter(scheme_id=int(scheme))
    if year:
        apps = apps.filter(academic_year__name=year)
    if request.GET.get("undertaking") == "missing":
        apps = apps.filter(Q(undertaking__isnull=True) | Q(undertaking__current_version__status="rejected"))
    if q:
        apps = apps.filter(Q(student__full_name__icontains=q) | Q(student__admission_number__icontains=q))
    return with_net_paid(apps).order_by("student__full_name"), {
        "q": q, "status": status, "scheme": scheme, "year": year,
        "undertaking": request.GET.get("undertaking", ""),
    }


PRINT_LIMIT = 3000


def add_exam_columns(rows):
    """Set row.exam_status (latest exam) and row.still_to_pay_back from prefetched records."""
    for app in rows:
        conditions = sorted(app.conditions.all(), key=lambda c: c.exam.start_date)
        app.exam_status = conditions[-1].get_status_display() if conditions else ""
        due = Decimal("0")
        for c in conditions:
            if c.status in (ConditionStatus.REPAYMENT_DUE, ConditionStatus.REPAID):
                back = sum((r.amount if r.kind == Repayment.Kind.REPAYMENT else -r.amount for r in c.repayments.all()),
                           start=Decimal("0"))
                due += (c.amount_due or Decimal("0")) - back
        app.still_to_pay_back = due
    return rows


def export_xlsx(rows):
    headers = [_("Admission number"), _("Name"), _("Class"), _("Scheme"), _("Academic year"), _("Status"),
               _("Amount sanctioned"), _("Money paid"), _("Exam"), _("Still to pay back")]
    data = [[a.student.admission_number, a.student.full_name, a.student.class_section, a.scheme.name, a.academic_year.name,
             a.get_status_display(), a.amount_sanctioned or "", a.net, a.exam_status, a.still_to_pay_back] for a in rows]
    response = HttpResponse(to_xlsx([str(h) for h in headers], data, sheet_title="Scholarships"),
                            content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = 'attachment; filename="scholarships.xlsx"'
    return response


class ScholarshipListView(ViewScholarships, View):
    def get(self, request):
        apps, filters = filtered_applications(request)
        apps = apps.prefetch_related("conditions__exam", "conditions__repayments")
        print_mode = request.GET.get("print") == "1"
        if request.GET.get("export") == "xlsx":
            return export_xlsx(add_exam_columns(list(apps[:PRINT_LIMIT])))
        if print_mode:
            paginated, rows = None, add_exam_columns(list(apps[:PRINT_LIMIT]))
            total = apps.count()
        else:
            paginated = Paginator(apps, PAGE_SIZE).get_page(request.GET.get("page"))
            rows, total = add_exam_columns(list(paginated.object_list)), paginated.paginator.count
        return live_list(request, "scholarships/list.html", "scholarships/_results.html", dict(
            page=paginated, rows=rows, total=total, print_mode=print_mode,
            statuses=ApplicationStatus.choices, exam_statuses=ConditionStatus.choices, schemes=Scheme.objects.all(),
            years=AcademicYear.objects.values_list("name", flat=True),
            can_edit=request.tenant.can(Perm.SCHOLARSHIPS_EDIT), **filters),
            found=ngettext("%(n)s scholarship found", "%(n)s scholarships found", total) % {"n": total},
            allow_live=not print_mode, nothing_yet=not Application.objects.exists())


# --- One application -------------------------------------------------------------------


def _application(pk):
    return get_object_or_404(Application.objects.select_related("student", "scheme"), pk=pk)


class ApplicationDetailView(ViewScholarships, View):
    def get(self, request, pk):
        application = _application(pk)
        can_edit = request.tenant.can(Perm.SCHOLARSHIPS_EDIT)
        can_pay = request.tenant.can(Perm.SCHOLARSHIPS_RECORD_PAYOUT)
        payments = list(application.payments.select_related("recorded_by", "reverses"))
        reversed_ids = {p.reverses_id for p in payments if p.reverses_id}
        target = services.correction_target(application)
        return page(request, "scholarships/detail.html",
                    application=application, student=application.student,
                    entries=application.status_entries.select_related("changed_by"),
                    payments=payments, reversed_ids=reversed_ids,
                    net_paid=application.net_paid,
                    next_statuses=[(s, ApplicationStatus(s).label) for s in ApplicationStatus
                                   if s in manual_next(application.status)] if can_edit else [],
                    correction_to=ApplicationStatus(target).label if (target and can_edit) else None,
                    can_edit=can_edit,
                    can_pay=can_pay and application.status in PAYMENT_ALLOWED,
                    can_link_undertaking=can_edit or can_pay,
                    **detail_extra(request, application))


def detail_extra(request, application):
    """The exam part of the application page."""
    conditions = list(application.conditions.select_related("exam", "due_confirmed_by"))
    for c in conditions:
        c.records = list(c.repayments.select_related("recorded_by", "proof_document"))
        c.reversed_ids = {r.reverses_id for r in c.records if r.reverses_id}
        c.can_mark_absent = cond.can_mark_absent_by_hand(c)
        back = cond.correction_back_to(c)
        c.correction_label = ConditionStatus(back).label if back and not c.records else None
    tracked = {c.exam_id for c in conditions}
    hand_exams = Exam.objects.filter(academic_year=application.academic_year).exclude(pk__in=tracked)
    return {
        "conditions": conditions,
        "can_confirm_due": request.tenant.can(Perm.SCHOLARSHIPS_CONFIRM_REPAYMENT_DUE),
        "can_mark_repaid": request.tenant.can(Perm.SCHOLARSHIPS_MARK_REPAID),
        "can_add_exam_by_hand": request.tenant.can(Perm.SCHOLARSHIPS_EDIT)
        and application.status == ApplicationStatus.PAID and hand_exams.exists(),
    }


class ApplicationCreateView(EditScholarships, View):
    def _page(self, request, form):
        return render(request, "form_page.html", {
            "form": form, "title": _("Add a scholarship application"), "back_url": reverse("scholarships:list"),
            "submit": _("Save the application"),
        })

    def get(self, request):
        if is_live_request(request):
            # The student picker: suggestions only (same view, so the same permission and institute checks).
            # Picking one only fills in the admission number; it never sends the form.
            q = " ".join(request.GET.get("q", "").split())[:100]
            return suggestions(request, find_students(q, limit=8) if len(q) >= 2 else [], pick="fill")
        initial = {"admission_number": request.GET.get("student", "")}
        return self._page(request, ApplicationForm(initial=initial))

    def post(self, request):
        form = ApplicationForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            if Application.objects.filter(student=form.student, scheme=d["scheme"], academic_year=d["academic_year"]
                                          ).exclude(status=ApplicationStatus.CANCELLED).exists():
                form.add_error(None, _("This student already has an application for this scheme and year."))
            else:
                application = services.create_application(
                    request=request, student=form.student, scheme=d["scheme"], academic_year=d["academic_year"],
                    applied_on=d["applied_on"], amount_sanctioned=d["amount_sanctioned"],
                    sanction_reference=d["sanction_reference"])
                messages.success(request, _("The application was added."))
                return redirect(application)
        return self._page(request, form)


class StatusChangeView(EditScholarships, View):
    """Move the application one step forward. The page says in plain words what will happen."""

    def _form(self, to_status, data=None):
        if to_status == ApplicationStatus.APPROVED:
            return ApproveForm(data, required=False, help_text=_("Can be left empty."))
        return ReasonForm(data, required=to_status in REASON_REQUIRED,
                          help_text="" if to_status in REASON_REQUIRED else _("Can be left empty."))

    def _page(self, request, application, to_status, form):
        label = ApplicationStatus(to_status).label
        warnings = []
        if to_status == ApplicationStatus.APPROVED and not application.undertaking_ok:
            warnings.append(_("The signed undertaking is missing. You can still approve, but add it soon.")
                            if not application.scheme.undertaking_blocks_approval else
                            _("This scheme needs a checked signed undertaking before approval."))
        return render(request, "form_page.html", {
            "form": form, "back_url": application.get_absolute_url(), "danger": to_status in REASON_REQUIRED,
            "title": _("Change to “%(status)s”?") % {"status": label},
            "intro": [_("%(student)s – %(scheme)s %(year)s. The status will change from “%(from)s” to “%(to)s”. "
                        "This is kept in the history with your name.") % {
                "student": application.student.full_name, "scheme": application.scheme, "year": application.academic_year,
                "from": application.get_status_display(), "to": label}],
            "warnings": warnings,
            "submit": _("Yes, change to “%(status)s”") % {"status": label},
        })

    def get(self, request, pk, to_status):
        application = _application(pk)
        if to_status not in manual_next(application.status):
            return redirect(application)
        return self._page(request, application, to_status, self._form(to_status))

    def post(self, request, pk, to_status):
        application = _application(pk)
        form = self._form(to_status, request.POST)
        if form.is_valid():
            d = form.cleaned_data
            try:
                services.change_status(request=request, application=application, to_status=to_status,
                                       reason=d.get("reason", ""), amount_sanctioned=d.get("amount_sanctioned"),
                                       sanction_reference=d.get("sanction_reference", ""))
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The status is now “%(status)s”.") % {"status": application.get_status_display()})
                return redirect(application)
        return self._page(request, application, to_status, form)


class CorrectStatusView(EditScholarships, View):
    def _page(self, request, application, form):
        target = services.correction_target(application)
        if target is None:
            return redirect(application)
        return render(request, "form_page.html", {
            "form": form, "back_url": application.get_absolute_url(), "danger": True,
            "title": _("Correct a mistake in the status?"),
            "intro": [_("The status goes back from “%(from)s” to “%(to)s”. Both changes stay in the history.") % {
                "from": application.get_status_display(), "to": ApplicationStatus(target).label}],
            "submit": _("Yes, go back to “%(status)s”") % {"status": ApplicationStatus(target).label},
        })

    def get(self, request, pk):
        return self._page(request, _application(pk), ReasonForm())

    def post(self, request, pk):
        application = _application(pk)
        form = ReasonForm(request.POST)
        if form.is_valid():
            try:
                services.correct_status(request=request, application=application, reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The mistake was corrected."))
                return redirect(application)
        return self._page(request, application, form)


# --- Payment records ---------------------------------------------------------------------


class PaymentView(RecordPayments, View):
    """Record that money was paid. Step 1: the details. Step 2: a plain confirmation. Then save."""

    def _form_page(self, request, application, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": application.get_absolute_url(),
            "title": _("Record a payment: %(name)s") % {"name": application.student.full_name},
            "intro": [_("This only records that scholarship money was paid. The portal does not send any money.")],
            "submit": _("Next: check the details"),
            "extra_hidden": {"step": "check"},
        })

    def get(self, request, pk):
        application = _application(pk)
        if application.status not in PAYMENT_ALLOWED:
            return redirect(application)
        return self._form_page(request, application, PaymentForm())

    def post(self, request, pk):
        application = _application(pk)
        form = PaymentForm(request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, application, form)
        d = form.cleaned_data
        if step in ("save", "save_next"):
            try:
                services.record_payment(request=request, application=application, amount=d["amount"],
                                        paid_on=d["paid_on"], reference=d["reference"], route=d["route"])
            except services.NotAllowed as exc:
                messages.error(request, str(exc))
                return redirect(application)
            messages.success(request, _("The payment of %(amount)s was recorded.") % {"amount": inr(d["amount"])})
            if step == "save_next":
                return redirect(f"{reverse('scholarships:list')}?status={ApplicationStatus.APPROVED}")
            return redirect(application)
        lines = [
            _("Student: %(name)s (admission number %(number)s)") % {
                "name": application.student.full_name, "number": application.student.admission_number},
            _("Scheme: %(scheme)s, %(year)s") % {"scheme": application.scheme, "year": application.academic_year},
            _("Amount paid: %(amount)s on %(date)s") % {"amount": inr(d["amount"]), "date": d["paid_on"].strftime("%d-%m-%Y")},
            _("Reference number: %(ref)s") % {"ref": d["reference"] or "—"},
            _("How the money went: %(route)s") % {"route": Payment.Route(d["route"]).label},
        ]
        if application.status == ApplicationStatus.APPROVED:
            lines.append(_("The status will change to “Money paid”."))
        lines.append(_("A payment record is never changed later. A mistake is fixed with a correction entry."))
        return render(request, "scholarships/confirm.html", {
            "title": _("Record this payment?"), "lines": lines, "form": form,
            "yes_label": _("Yes, record the payment of %(amount)s") % {"amount": inr(d["amount"])},
            "next_label": _("Yes, and record the next payment"),
        })


class ReversePaymentView(EditScholarships, View):
    def _payment(self, pk, payment_pk):
        application = _application(pk)
        payment = get_object_or_404(application.payments, pk=payment_pk, kind=Payment.Kind.PAYMENT)
        return application, payment

    def _form_page(self, request, application, payment, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": application.get_absolute_url(), "danger": True,
            "title": _("Correct a mistake in a payment record"),
            "intro": [_("Payment of %(amount)s on %(date)s. A correction entry of the same amount is added; "
                        "the original record stays visible.") % {
                "amount": inr(payment.amount), "date": payment.paid_on.strftime("%d-%m-%Y")}],
            "submit": _("Next: check"), "extra_hidden": {"step": "check"},
        })

    def get(self, request, pk, payment_pk):
        application, payment = self._payment(pk, payment_pk)
        return self._form_page(request, application, payment, ReasonForm())

    def post(self, request, pk, payment_pk):
        application, payment = self._payment(pk, payment_pk)
        form = ReasonForm(request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, application, payment, form)
        if step == "save":
            try:
                services.reverse_payment(request=request, payment=payment, reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, _("The payment record was corrected."))
            return redirect(application)
        lines = [_("The payment of %(amount)s on %(date)s will be cancelled by a correction entry.") % {
            "amount": inr(payment.amount), "date": payment.paid_on.strftime("%d-%m-%Y")}]
        if application.status == ApplicationStatus.PAID and application.net_paid - payment.amount <= 0:
            lines.append(_("No payment will be left, so the status goes back to “Approved”."))
        lines.append(_("Why: %(reason)s") % {"reason": form.cleaned_data["reason"]})
        return render(request, "scholarships/confirm.html", {
            "title": _("Cancel this payment record?"), "lines": lines, "form": form, "danger": True,
            "yes_label": _("Yes, cancel the payment of %(amount)s") % {"amount": inr(payment.amount)},
        })


# --- Signed undertaking ------------------------------------------------------------------


class UndertakingView(ViewScholarships, View):
    def _check(self, request):
        if not (request.tenant.can(Perm.SCHOLARSHIPS_EDIT) or request.tenant.can(Perm.SCHOLARSHIPS_RECORD_PAYOUT)):
            deny(request, "undertaking not allowed")

    def _page(self, request, application, upload_form, choose_form):
        return render(request, "scholarships/undertaking.html", {
            "application": application, "upload_form": upload_form, "choose_form": choose_form,
            "has_existing": services.student_undertakings(application).exists(),
        })

    def get(self, request, pk):
        self._check(request)
        application = _application(pk)
        return self._page(request, application, UndertakingUploadForm(),
                          UndertakingChooseForm(documents=services.student_undertakings(application)))

    def post(self, request, pk):
        self._check(request)
        application = _application(pk)
        upload_form = UndertakingUploadForm()
        choose_form = UndertakingChooseForm(documents=services.student_undertakings(application))
        try:
            if "file" in request.FILES:
                upload_form = UndertakingUploadForm(request.POST, request.FILES)
                if upload_form.is_valid():
                    services.upload_undertaking(request=request, application=application,
                                                checked=upload_form.cleaned_data["file"])
                    messages.success(request, _("The signed undertaking was added. It now waits to be checked on the Documents tab."))
                    return redirect(application)
            else:
                choose_form = UndertakingChooseForm(request.POST, documents=services.student_undertakings(application))
                if choose_form.is_valid():
                    services.link_undertaking(request=request, application=application,
                                              document=choose_form.cleaned_data["document"])
                    messages.success(request, _("The signed undertaking is now linked to this scholarship."))
                    return redirect(application)
        except (services.NotAllowed, document_services.NotAllowed) as exc:
            messages.error(request, str(exc))
        return self._page(request, application, upload_form, choose_form)


# --- Schemes -----------------------------------------------------------------------------


class SchemeListView(ViewScholarships, View):
    def get(self, request):
        return page(request, "scholarships/schemes.html", schemes=Scheme.objects.all(),
                    can_edit=request.tenant.can(Perm.SCHOLARSHIPS_EDIT))


class SchemeEditView(EditScholarships, View):
    def _page(self, request, form, scheme):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("scholarships:schemes"), "submit": _("Save the scheme"),
            "title": _("Change the scheme: %(name)s") % {"name": scheme.name} if scheme.pk else _("Add a scholarship scheme"),
        })

    def get(self, request, pk=None):
        scheme = get_object_or_404(Scheme, pk=pk) if pk else Scheme()
        return self._page(request, SchemeForm(instance=scheme), scheme)

    def post(self, request, pk=None):
        scheme = get_object_or_404(Scheme, pk=pk) if pk else Scheme()
        form = SchemeForm(request.POST, instance=scheme)
        if form.is_valid():
            saved = form.save()
            services.audit.record("scholarship_scheme_saved", request=request, target=saved,
                                  changes={"fields": form.changed_data})
            messages.success(request, _("The scheme %(name)s was saved.") % {"name": saved.name})
            return redirect("scholarships:schemes")
        return self._page(request, form, scheme)


# --- Student profile tab -------------------------------------------------------------------


def tab_context(request, student):
    return {"scholarship_applications": with_net_paid(
        Application.objects.filter(student=student).select_related("scheme", "academic_year")).order_by("-academic_year__name")}



# --- Exams to track ---------------------------------------------------------------------------


class ExamsToTrackView(ViewScholarships, View):
    def get(self, request):
        rows = []
        for exam in Exam.objects.all():
            track, older = cond.candidates(exam)
            rows.append((exam, exam.scholarship_conditions.count(), len(track), older))
        return page(request, "scholarships/exams.html", rows=rows, can_edit=request.tenant.can(Perm.SCHOLARSHIPS_EDIT))


class TrackExamView(EditScholarships, View):
    def get(self, request, exam_pk):
        exam = get_object_or_404(Exam, pk=exam_pk)
        track, older = cond.candidates(exam)
        lines = [
            _("Exam: %(exam)s, first day %(date)s, classes %(classes)s.") % {
                "exam": exam.name, "date": exam.start_date.strftime("%d-%m-%Y"), "classes": ", ".join(exam.class_names)},
            _("%(count)s students with scholarship money paid in %(year)s must sit this exam. They will be followed up: "
              "if one is absent, the chairman or head can ask for the money back.") % {"count": len(track), "year": exam.academic_year},
        ]
        if older:
            lines.append(_("%(count)s students are not included because their money was paid after this exam started. "
                           "The head can add the exam to such a scholarship by hand, with a reason.") % {"count": len(older)})
        return render(request, "confirm.html", {
            "title": _("Follow up scholarship students for this exam?"), "lines": lines,
            "yes_label": _("Yes, follow up %(count)s students") % {"count": len(track)},
            "back_url": reverse("scholarships:exams"),
        })

    def post(self, request, exam_pk):
        exam = get_object_or_404(Exam, pk=exam_pk)
        count, older = cond.track_exam(request=request, exam=exam)
        messages.success(request, _("%(count)s scholarship students are now followed up for %(exam)s.") % {
            "count": count, "exam": exam.name})
        return redirect("scholarships:exams")


class ExamByHandView(EditScholarships, View):
    def _page(self, request, application, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": application.get_absolute_url(),
            "title": _("Add an exam by hand: %(name)s") % {"name": application.student.full_name},
            "intro": [_("Use this for an exam that started before the money was paid, when the scheme's rule still applies.")],
            "submit": _("Add the exam"),
        })

    def _exams(self, application):
        return Exam.objects.filter(academic_year=application.academic_year).exclude(scholarship_conditions__application=application)

    def get(self, request, pk):
        application = _application(pk)
        return self._page(request, application, ExamByHandForm(exams=self._exams(application)))

    def post(self, request, pk):
        application = _application(pk)
        form = ExamByHandForm(request.POST, exams=self._exams(application))
        if form.is_valid():
            try:
                cond.add_by_hand(request=request, application=application, exam=form.cleaned_data["exam"],
                                 reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The exam was added."))
                return redirect(application)
        return self._page(request, application, form)


# --- Absent list and "Must pay back" ----------------------------------------------------------


def _conditions():
    return ExamCondition.objects.select_related("application__student", "application__scheme", "exam")


class AbsentListView(ViewScholarships, View):
    def get(self, request):
        absent = list(_conditions().filter(status=ConditionStatus.ABSENT).order_by(
            "exam__start_date", "application__student__full_name"))
        for c in absent:
            c.net_paid = c.application.net_paid
        no_attendance = _conditions().filter(status=ConditionStatus.EXAM_PENDING, exam__start_date__lt=timezone.localdate())
        return page(request, "scholarships/absent.html", absent=absent, no_attendance=no_attendance,
                    can_confirm=request.tenant.can(Perm.SCHOLARSHIPS_CONFIRM_REPAYMENT_DUE))


def _condition(pk):
    return get_object_or_404(_conditions(), pk=pk)


class ConfirmDueView(InstitutePermissionRequiredMixin, View):
    """A person confirms "Must pay back" for one student, after seeing the amount."""

    permission_required = Perm.SCHOLARSHIPS_CONFIRM_REPAYMENT_DUE

    def _form_page(self, request, condition, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("scholarships:absent"),
            "title": _("Must pay back: %(name)s") % {"name": condition.application.student.full_name},
            "intro": [_("%(name)s was absent from %(exam)s. Money paid: %(paid)s.") % {
                "name": condition.application.student.full_name, "exam": condition.exam.name,
                "paid": inr(condition.application.net_paid)}],
            "submit": _("Next: check"), "extra_hidden": {"step": "check"},
        })

    def get(self, request, pk):
        condition = _condition(pk)
        if condition.status != ConditionStatus.ABSENT:
            return redirect(condition.application)
        return self._form_page(request, condition, DueForm(initial={"amount": condition.application.net_paid}))

    def post(self, request, pk):
        condition = _condition(pk)
        form = DueForm(request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, condition, form)
        d = form.cleaned_data
        if step == "save":
            try:
                cond.confirm_repayment_due(request=request, condition=condition, amount=d["amount"], reason=d["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._form_page(request, condition, form)
            messages.success(request, _("%(name)s must now pay back %(amount)s.") % {
                "name": condition.application.student.full_name, "amount": inr(d["amount"])})
            return redirect("scholarships:absent")
        student = condition.application.student
        lines = [
            _("Student: %(name)s (admission number %(number)s), %(class)s") % {
                "name": student.full_name, "number": student.admission_number, "class": student.class_section},
            _("Absent from: %(exam)s") % {"exam": condition.exam.name},
            _("Amount to pay back: %(amount)s") % {"amount": inr(d["amount"])},
            _("The status becomes “Must pay back”, with your name and today's date. It stays even if the student leaves the institute."),
        ]
        if d["reason"]:
            lines.append(_("Why the amount is different: %(reason)s") % {"reason": d["reason"]})
        return render(request, "scholarships/confirm.html", {
            "title": _("Confirm: must pay back %(amount)s?") % {"amount": inr(d["amount"])}, "lines": lines, "form": form,
            "yes_label": _("Yes, %(name)s must pay back %(amount)s") % {"name": student.full_name, "amount": inr(d["amount"])},
        })


class CorrectConditionView(EditScholarships, View):
    def _page(self, request, condition, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": condition.application.get_absolute_url(), "danger": True,
            "title": _("Correct a mistake: back to “Absent from exam”?"),
            "intro": [_("%(name)s is now “%(status)s” for %(exam)s. The status goes back to “Absent from exam”; "
                        "both changes stay in the history.") % {
                "name": condition.application.student.full_name, "status": condition.get_status_display(),
                "exam": condition.exam.name}],
            "submit": _("Yes, go back to “Absent from exam”"),
        })

    def get(self, request, pk):
        return self._page(request, _condition(pk), ReasonForm())

    def post(self, request, pk):
        condition = _condition(pk)
        form = ReasonForm(request.POST)
        if form.is_valid():
            try:
                cond.correct_condition(request=request, condition=condition, reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The mistake was corrected."))
                return redirect(condition.application)
        return self._page(request, condition, form)


class PayBackListView(ViewScholarships, View):
    def get(self, request):
        show_paid = request.GET.get("show") == "repaid"
        statuses = [ConditionStatus.REPAID] if show_paid else [ConditionStatus.REPAYMENT_DUE]
        rows = list(_conditions().filter(status__in=statuses).order_by(
            "application__student__full_name"))
        total_due = sum((c.balance for c in rows), start=0)
        heading = _("Scholarships paid back") if show_paid else _("Scholarship students who must pay back")
        return live_list(request, "scholarships/pay_back.html", "scholarships/_pay_back_results.html", dict(
            rows=rows, show_paid=show_paid, total_due=total_due, can_record=request.tenant.can(Perm.SCHOLARSHIPS_MARK_REPAID)),
            found=ngettext("%(n)s student", "%(n)s students", len(rows)) % {"n": len(rows)}, heading=heading,
            nothing_yet=not rows)  # no search here: an empty tab is "nobody yet", not "nothing matches"


class RepaymentView(InstitutePermissionRequiredMixin, View):
    """Record paying back: details (with a reference or a proof), then a plain confirmation."""

    permission_required = Perm.SCHOLARSHIPS_MARK_REPAID

    def _proofs(self, condition):
        return StudentDocument.objects.filter(student=condition.application.student,
                                              document_type__category="scholarships").select_related("document_type")

    def _form_page(self, request, condition, form):
        return render(request, "scholarships/repayment_form.html", {
            "condition": condition, "form": form, "student": condition.application.student,
        })

    def get(self, request, pk):
        condition = _condition(pk)
        if condition.status != ConditionStatus.REPAYMENT_DUE:
            return redirect(condition.application)
        initial = {"proof_document": request.GET.get("proof")} if request.GET.get("proof", "").isdigit() else {}
        return self._form_page(request, condition, RepaymentForm(proofs=self._proofs(condition), initial=initial))

    def post(self, request, pk):
        condition = _condition(pk)
        form = RepaymentForm(request.POST, proofs=self._proofs(condition))
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, condition, form)
        d = form.cleaned_data
        if step == "save":
            try:
                cond.record_repayment(request=request, condition=condition, amount=d["amount"], paid_on=d["paid_on"],
                                      reference=d["reference"], proof_document=d["proof_document"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._form_page(request, condition, form)
            messages.success(request, _("Paying back of %(amount)s was recorded.") % {"amount": inr(d["amount"])})
            return redirect("scholarships:pay_back")
        balance_after = condition.balance - d["amount"]
        if d["amount"] > condition.balance:
            form.add_error("amount", _("This is more than is still to be paid back (%(balance)s).") % {"balance": inr(condition.balance)})
            return self._form_page(request, condition, form)
        student = condition.application.student
        lines = [
            _("Student: %(name)s (admission number %(number)s)") % {"name": student.full_name, "number": student.admission_number},
            _("Amount paid back: %(amount)s on %(date)s") % {"amount": inr(d["amount"]), "date": d["paid_on"].strftime("%d-%m-%Y")},
            _("Receipt or reference number: %(ref)s") % {"ref": d["reference"] or "—"},
            _("Proof document: %(doc)s") % {"doc": d["proof_document"] or "—"},
            _("Still to pay back after this: %(balance)s") % {"balance": inr(balance_after)},
        ]
        if balance_after <= 0:
            lines.append(_("Everything will be paid back, so the status becomes “Paid back”."))
        lines.append(_("This record is never changed later. A mistake is fixed with a correction entry."))
        return render(request, "scholarships/confirm.html", {
            "title": _("Record paying back of %(amount)s?") % {"amount": inr(d["amount"])}, "lines": lines, "form": form,
            "yes_label": _("Yes, record %(amount)s paid back") % {"amount": inr(d["amount"])},
        })


class ProofUploadView(InstitutePermissionRequiredMixin, View):
    """Add a proof document (scan or photo) before recording the paying back."""

    permission_required = Perm.SCHOLARSHIPS_MARK_REPAID

    def post(self, request, pk):
        condition = _condition(pk)
        form = UndertakingUploadForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                document = cond.upload_proof(request=request, condition=condition, checked=form.cleaned_data["file"],
                                             paid_on=timezone.localdate())
            except document_services.NotAllowed as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, _("The proof was added to the student's Documents tab. Now fill in the paying back."))
                return redirect(f"{reverse('scholarships:repayment', args=[condition.pk])}?proof={document.pk}")
        else:
            for errors in form.errors.values():
                for e in errors:
                    messages.error(request, e)
        return redirect("scholarships:repayment", pk=condition.pk)


class ReverseRepaymentView(EditScholarships, View):
    def _record(self, pk, repayment_pk):
        condition = _condition(pk)
        return condition, get_object_or_404(condition.repayments, pk=repayment_pk, kind=Repayment.Kind.REPAYMENT)

    def _form_page(self, request, condition, record, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": condition.application.get_absolute_url(), "danger": True,
            "title": _("Correct a mistake in a paying-back record"),
            "intro": [_("Paying back of %(amount)s on %(date)s. A correction entry of the same amount is added; "
                        "the original record stays visible.") % {"amount": inr(record.amount),
                                                                  "date": record.paid_on.strftime("%d-%m-%Y")}],
            "submit": _("Next: check"), "extra_hidden": {"step": "check"},
        })

    def get(self, request, pk, repayment_pk):
        condition, record = self._record(pk, repayment_pk)
        return self._form_page(request, condition, record, ReasonForm())

    def post(self, request, pk, repayment_pk):
        condition, record = self._record(pk, repayment_pk)
        form = ReasonForm(request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, condition, record, form)
        if step == "save":
            try:
                cond.reverse_repayment(request=request, repayment=record, reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, _("The paying-back record was corrected."))
            return redirect(condition.application)
        lines = [_("The paying back of %(amount)s on %(date)s will be cancelled by a correction entry.") % {
            "amount": inr(record.amount), "date": record.paid_on.strftime("%d-%m-%Y")}]
        if condition.status == ConditionStatus.REPAID:
            lines.append(_("The status goes back to “Must pay back”."))
        lines.append(_("Why: %(reason)s") % {"reason": form.cleaned_data["reason"]})
        return render(request, "scholarships/confirm.html", {
            "title": _("Cancel this paying-back record?"), "lines": lines, "form": form, "danger": True,
            "yes_label": _("Yes, cancel %(amount)s") % {"amount": inr(record.amount)},
        })


# --- Scholarship list upload (Data tools) ------------------------------------------------------


class ImportScholarships(InstitutePermissionRequiredMixin):
    permission_required = Perm.SCHOLARSHIPS_IMPORT


class ImportStartView(ImportScholarships, View):
    def _page(self, request, form):
        return page(request, "scholarships/import_start.html", form=form,
                    recent=ScholarshipImport.objects.select_related("uploaded_by")[:10])

    def get(self, request):
        importer.clear_expired()
        return self._page(request, ImportUploadForm())

    def post(self, request):
        importer.clear_expired()
        form = ImportUploadForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                batch = importer.create_preview(uploaded=form.cleaned_data["file"], user=request.user)
            except ImportFileError as exc:
                form.add_error("file", str(exc))
            else:
                return redirect("scholarships:import_preview", pk=batch.pk)
        return self._page(request, form)


class ImportTemplateView(ImportScholarships, View):
    def get(self, request, fmt):
        if fmt not in ("csv", "xlsx"):
            raise Http404()
        content_type = "text/csv; charset=utf-8" if fmt == "csv" else XLSX_CONTENT_TYPE
        response = HttpResponse(importer.template_file(fmt), content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="scholarship-list.{fmt}"'
        return response


class ImportPreviewView(ImportScholarships, View):
    def get(self, request, pk):
        importer.clear_expired()
        batch = get_object_or_404(ScholarshipImport, pk=pk)
        rows = sorted(batch.rows, key=lambda r: (not r["errors"], not r["warnings"], r["row"]))
        return page(request, "scholarships/import_preview.html", batch=batch, rows=rows,
                    ok_count=batch.row_count - batch.error_count,
                    expired=batch.state == ScholarshipImport.State.PREVIEW and importer.is_expired(batch),
                    status_labels=dict(ApplicationStatus.choices))


class ImportConfirmView(ImportScholarships, View):
    def post(self, request, pk):
        batch = get_object_or_404(ScholarshipImport, pk=pk)
        try:
            count = importer.save_import(request=request, batch=batch)
        except importer.ImportNotAllowed as exc:
            messages.error(request, str(exc))
            return redirect("scholarships:import_preview", pk=pk)
        messages.success(request, _("%(count)s scholarships from %(file)s were saved.") % {"count": count, "file": batch.file_name})
        return redirect("scholarships:list")


class ImportCancelView(ImportScholarships, View):
    def post(self, request, pk):
        importer.cancel(request=request, batch=get_object_or_404(ScholarshipImport, pk=pk))
        messages.info(request, _("Cancelled. Nothing was saved."))
        return redirect("scholarships:import")


class MarkAbsentView(InstitutePermissionRequiredMixin, View):
    """Chairman or head: mark a followed-up student with no attendance (e.g. who left) as absent."""

    permission_required = Perm.SCHOLARSHIPS_CONFIRM_REPAYMENT_DUE

    def _form_page(self, request, condition, form):
        student = condition.application.student
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("scholarships:absent"),
            "title": _("Mark as absent from exam: %(name)s") % {"name": student.full_name},
            "intro": [_("%(name)s has no attendance mark for %(exam)s. Study status: %(status)s.") % {
                "name": student.full_name, "exam": condition.exam.name, "status": student.get_status_display()}],
            "submit": _("Next: check"), "extra_hidden": {"step": "check"},
        })

    def get(self, request, pk):
        condition = _condition(pk)
        if not cond.can_mark_absent_by_hand(condition):
            return redirect(condition.application)
        return self._form_page(request, condition, ReasonForm(
            help_text=_("For example: left the institute on 12-01-2027 and did not sit the exam.")))

    def post(self, request, pk):
        condition = _condition(pk)
        form = ReasonForm(request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, condition, form)
        if step == "save":
            try:
                cond.mark_absent_by_hand(request=request, condition=condition, reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._form_page(request, condition, form)
            messages.success(request, _("%(name)s is now marked absent from the exam. You can now confirm “Must pay back”.") % {
                "name": condition.application.student.full_name})
            return redirect("scholarships:absent")
        student = condition.application.student
        left = student.status_changes.filter(to_status="left").order_by("-changed_at").first()
        lines = [
            _("Student: %(name)s (admission number %(number)s)") % {"name": student.full_name, "number": student.admission_number},
            _("Study status: %(status)s") % {"status": student.get_status_display()}
            + (_(" (from %(date)s)") % {"date": left.effective_date.strftime("%d-%m-%Y")} if left and student.status == "left" else ""),
            _("Exam: %(exam)s, first day %(date)s") % {"exam": condition.exam.name, "date": condition.exam.start_date.strftime("%d-%m-%Y")},
            _("Why: %(reason)s") % {"reason": form.cleaned_data["reason"]},
            _("The status becomes “Absent from exam”. You can then confirm “Must pay back”. "
              "This is kept in the history and the activity log, and can be undone with “Correct a mistake”."),
        ]
        return render(request, "scholarships/confirm.html", {
            "title": _("Mark %(name)s as absent from the exam?") % {"name": student.full_name}, "lines": lines, "form": form,
            "yes_label": _("Yes, mark as absent from exam"),
        })
