from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Case, DecimalField, F, Q, Sum, Value, When
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View

from apps.core.mixins import InstitutePermissionRequiredMixin, deny
from apps.core.roles import Perm
from apps.core.templatetags.display import inr
from apps.documents import services as document_services

from . import services
from .forms import (ApplicationForm, ApproveForm, PaymentForm, ReasonForm, SchemeForm, UndertakingChooseForm,
                    UndertakingUploadForm)
from .models import Application, Payment, Scheme
from .status import PAYMENT_ALLOWED, REASON_REQUIRED, ApplicationStatus, manual_next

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
    if scheme.isdigit():
        apps = apps.filter(scheme_id=int(scheme))
    if year:
        apps = apps.filter(academic_year=year)
    if request.GET.get("undertaking") == "missing":
        apps = apps.filter(Q(undertaking__isnull=True) | Q(undertaking__current_version__status="rejected"))
    if q:
        apps = apps.filter(Q(student__full_name__icontains=q) | Q(student__admission_number__icontains=q))
    return with_net_paid(apps).order_by("student__class_name", "student__full_name"), {
        "q": q, "status": status, "scheme": scheme, "year": year,
        "undertaking": request.GET.get("undertaking", ""),
    }


class ScholarshipListView(ViewScholarships, View):
    def get(self, request):
        apps, filters = filtered_applications(request)
        paginated = Paginator(apps, PAGE_SIZE).get_page(request.GET.get("page"))
        params = request.GET.copy()
        params.pop("page", None)
        return page(request, "scholarships/list.html",
                    page=paginated, rows=paginated.object_list, total=paginated.paginator.count,
                    statuses=ApplicationStatus.choices, schemes=Scheme.objects.all(),
                    years=Application.objects.order_by("-academic_year").values_list("academic_year", flat=True).distinct(),
                    querystring=params.urlencode(), can_edit=request.tenant.can(Perm.SCHOLARSHIPS_EDIT),
                    **filters)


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
    """Hook for the exam part of the page (added with exam conditions)."""
    return {}


class ApplicationCreateView(EditScholarships, View):
    def _page(self, request, form):
        return render(request, "form_page.html", {
            "form": form, "title": _("Add a scholarship application"), "back_url": reverse("scholarships:list"),
            "submit": _("Save the application"),
        })

    def get(self, request):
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
        Application.objects.filter(student=student).select_related("scheme")).order_by("-academic_year")}
